"""LLM verdict: ask an LLM (Bedrock in AWS, Ollama locally) to explain each cost anomaly.

One Converse-style call per anomaly (llm_clients.py has the backends).
The model must reply with JSON, which Pydantic validates. If the LLM call
fails or the reply is not valid JSON, the anomaly still gets a safe fallback
verdict, so an alert is never lost because of the LLM.
"""

import json
import logging
from typing import Literal

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, Field, ValidationError

from llm_clients import LLMError, make_client

logger = logging.getLogger(__name__)

MAX_TOKENS = 400        # caps reply length and cost per call
TEMPERATURE = 0.2       # low: a verdict should be focused and repeatable
MAX_CALLS = 5           # cost guard: at most 5 LLM calls per run

SYSTEM_PROMPT = """You are an AWS cost analyst. You get one cost anomaly as JSON.
Reply with ONLY a JSON object, no markdown, no extra text, with exactly these keys:
  "likely_cause":     one or two sentences on the most likely cause
  "risk":             "low", "medium" or "high" (how bad if left running)
  "suggested_action": one short sentence the engineer should do next
  "action":           one of "none", "investigate", "scale_down", "stop"
Never suggest deleting data. If unsure, use "investigate"."""


class Verdict(BaseModel):
    """The shape the LLM must return. Anything else is rejected."""

    likely_cause: str = Field(min_length=1, max_length=500)
    risk: Literal["low", "medium", "high"]
    suggested_action: str = Field(min_length=1, max_length=300)
    action: Literal["none", "investigate", "scale_down", "stop"]


def fallback_verdict(reason: str) -> dict:
    """Used when the LLM call fails: alert anyway, ask a human to look."""
    return {
        "likely_cause": f"LLM verdict unavailable ({reason}).",
        "risk": "medium",
        "suggested_action": "Check Cost Explorer for this service manually.",
        "action": "investigate",
        "llm_ok": False,
    }


def build_prompt(anomaly: dict) -> str:
    """Turn an anomaly into the user message. Only cost facts, no account IDs."""
    facts = {
        "date": anomaly.get("date"),
        "service": anomaly.get("service"),
        "amount_usd": anomaly.get("amount"),
        "baseline_usd": anomaly.get("baseline"),
        "increase_usd": anomaly.get("increase"),
        "detection_method": anomaly.get("method"),
        "is_estimated": anomaly.get("estimated"),
    }
    return "Explain this AWS cost anomaly:\n" + json.dumps(facts, indent=2)


def parse_verdict(text: str) -> Verdict:
    """Strip ```json fences if the model added them, then validate."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.removeprefix("json").strip()
    return Verdict.model_validate_json(cleaned)


def get_verdict(anomaly: dict, client, model_id: str) -> dict:
    """One Bedrock call for one anomaly. Always returns a verdict dict."""
    try:
        response = client.converse(
            modelId=model_id,
            system=[{"text": SYSTEM_PROMPT}],
            messages=[{"role": "user", "content": [{"text": build_prompt(anomaly)}]}],
            inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": TEMPERATURE},
        )
    except (ClientError, BotoCoreError, LLMError) as err:
        logger.warning("LLM call failed", extra={"error": str(err)})
        return fallback_verdict("LLM error")

    usage = response.get("usage", {})
    logger.info(
        "LLM verdict",
        extra={
            "service": anomaly.get("service"),
            "input_tokens": usage.get("inputTokens"),
            "output_tokens": usage.get("outputTokens"),
        },
    )

    try:
        text = response["output"]["message"]["content"][0]["text"]
        verdict = parse_verdict(text)
    except (KeyError, IndexError, ValidationError) as err:
        logger.warning("Invalid LLM reply", extra={"error": str(err)})
        return fallback_verdict("invalid LLM reply")

    return {**verdict.model_dump(), "llm_ok": True}


def explain_anomalies(anomalies: list[dict], client=None, model_id: str | None = None) -> list[dict]:
    """Add a verdict to each anomaly, at most MAX_CALLS LLM calls per run."""
    if not anomalies:
        return []

    if client is None:
        # LLM_PROVIDER picks the backend: bedrock (default, Lambda) or ollama (local)
        client, default_model = make_client(json_schema=Verdict.model_json_schema())
        model_id = model_id or default_model

    # Biggest increases first, so the cap drops the least important ones
    ranked = sorted(anomalies, key=lambda a: a.get("increase", 0), reverse=True)

    results = []
    for i, anomaly in enumerate(ranked):
        if i < MAX_CALLS:
            verdict = get_verdict(anomaly, client, model_id)
        else:
            verdict = fallback_verdict("LLM call limit reached")
        results.append({**anomaly, "verdict": verdict})
    return results