"""Tests for src/verdict.py with a fake Bedrock client (no AWS calls, no cost)."""

import json

import pytest
from botocore.exceptions import ClientError

from verdict import MAX_CALLS, explain_anomalies, get_verdict, parse_verdict

MODEL_ID = "test-model"

ANOMALY = {
    "date": "2026-12-09",
    "service": "Amazon Elastic Compute Cloud - Compute",
    "amount": 8.40,
    "baseline": 1.20,
    "increase": 7.20,
    "z_score": 81.7,
    "estimated": True,
    "method": "zscore",
}

GOOD_REPLY = {
    "likely_cause": "A larger or extra EC2 instance was started and left running.",
    "risk": "high",
    "suggested_action": "Find instances launched yesterday and stop any that are unused.",
    "action": "stop",
}


def converse_response(text: str) -> dict:
    """The shape bedrock-runtime converse() returns, cut to what we use."""
    return {
        "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
        "stopReason": "end_turn",
        "usage": {"inputTokens": 180, "outputTokens": 60, "totalTokens": 240},
    }


class FakeBedrock:
    """Stands in for boto3.client('bedrock-runtime'). Records every call."""

    def __init__(self, reply_text: str = "", error: Exception | None = None):
        self.reply_text = reply_text
        self.error = error
        self.calls = []

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return converse_response(self.reply_text)


def throttling_error() -> ClientError:
    return ClientError(
        {"Error": {"Code": "ThrottlingException", "Message": "Too many tokens per day"}},
        "Converse",
    )


def test_valid_reply_becomes_verdict():
    fake = FakeBedrock(json.dumps(GOOD_REPLY))
    verdict = get_verdict(ANOMALY, fake, MODEL_ID)
    assert verdict["risk"] == "high"
    assert verdict["action"] == "stop"
    assert verdict["llm_ok"] is True


def test_request_is_built_correctly():
    fake = FakeBedrock(json.dumps(GOOD_REPLY))
    get_verdict(ANOMALY, fake, MODEL_ID)
    call = fake.calls[0]
    assert call["modelId"] == MODEL_ID
    assert call["inferenceConfig"]["maxTokens"] <= 400
    prompt = call["messages"][0]["content"][0]["text"]
    assert "Elastic Compute Cloud" in prompt


def test_markdown_fences_are_stripped():
    text = "```json\n" + json.dumps(GOOD_REPLY) + "\n```"
    assert parse_verdict(text).risk == "high"


def test_bad_risk_value_falls_back():
    bad = {**GOOD_REPLY, "risk": "catastrophic"}
    verdict = get_verdict(ANOMALY, FakeBedrock(json.dumps(bad)), MODEL_ID)
    assert verdict["llm_ok"] is False
    assert verdict["action"] == "investigate"


def test_non_json_reply_falls_back():
    verdict = get_verdict(ANOMALY, FakeBedrock("Sure! The cause is EC2."), MODEL_ID)
    assert verdict["llm_ok"] is False


def test_throttling_falls_back():
    verdict = get_verdict(ANOMALY, FakeBedrock(error=throttling_error()), MODEL_ID)
    assert verdict["llm_ok"] is False
    assert "LLM error" in verdict["likely_cause"]


def test_no_anomalies_means_no_calls():
    fake = FakeBedrock(json.dumps(GOOD_REPLY))
    assert explain_anomalies([], client=fake, model_id=MODEL_ID) == []
    assert fake.calls == []


def test_call_limit_keeps_biggest_increases():
    many = [{**ANOMALY, "service": f"svc{i}", "increase": float(i)} for i in range(MAX_CALLS + 3)]
    fake = FakeBedrock(json.dumps(GOOD_REPLY))
    results = explain_anomalies(many, client=fake, model_id=MODEL_ID)

    assert len(fake.calls) == MAX_CALLS
    assert len(results) == len(many)
    assert results[0]["increase"] == max(a["increase"] for a in many)
    assert results[-1]["verdict"]["llm_ok"] is False


@pytest.mark.parametrize("missing", ["likely_cause", "risk", "suggested_action", "action"])
def test_missing_key_falls_back(missing):
    reply = {k: v for k, v in GOOD_REPLY.items() if k != missing}
    verdict = get_verdict(ANOMALY, FakeBedrock(json.dumps(reply)), MODEL_ID)
    assert verdict["llm_ok"] is False


def test_one_word_suggested_action_falls_back():
    lazy = {**GOOD_REPLY, "suggested_action": "investigate"}
    verdict = get_verdict(ANOMALY, FakeBedrock(json.dumps(lazy)), MODEL_ID)
    assert verdict["llm_ok"] is False
