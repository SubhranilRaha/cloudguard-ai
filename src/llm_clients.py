"""LLM backends with one shape: client.converse(...) -> Bedrock Converse response.

verdict.py only ever calls client.converse(), so any backend that returns the
same response shape can be plugged in:

  LLM_PROVIDER=bedrock  (default)  boto3 bedrock-runtime client, used in Lambda
  LLM_PROVIDER=ollama              local Ollama server, used on the Mac only

This is the adapter pattern: OllamaClient translates the Converse request into
Ollama's /api/chat request, and Ollama's reply back into the Converse shape.
"""

import json
import os
import urllib.error
import urllib.request

DEFAULT_BEDROCK_MODEL = "apac.amazon.nova-lite-v1:0"
DEFAULT_BEDROCK_REGION = "ap-south-1"
DEFAULT_OLLAMA_MODEL = "llama3.2:3b"
DEFAULT_OLLAMA_HOST = "http://localhost:11434"


class LLMError(Exception):
    """Any failure talking to a non-AWS backend (connection, HTTP status, bad body)."""


class OllamaClient:
    """Talks to a local Ollama server but looks like bedrock-runtime to the caller."""

    def __init__(self, host: str = DEFAULT_OLLAMA_HOST, json_schema: dict | None = None, timeout: int = 120):
        self.url = host.rstrip("/") + "/api/chat"
        self.json_schema = json_schema      # Ollama constrains the reply to this JSON schema
        self.timeout = timeout

    def converse(self, modelId, messages, system=None, inferenceConfig=None, **_ignored):
        config = inferenceConfig or {}

        # Converse keeps the system prompt separate; Ollama wants it as the first message
        chat = [{"role": "system", "content": block["text"]} for block in (system or [])]
        for message in messages:
            text = "".join(block.get("text", "") for block in message["content"])
            chat.append({"role": message["role"], "content": text})

        body = {
            "model": modelId,
            "messages": chat,
            "stream": False,                                   # one JSON reply, not chunks
            "format": self.json_schema or "json",
            "options": {
                "temperature": config.get("temperature", 0.2),
                "num_predict": config.get("maxTokens", 400),   # Ollama's name for maxTokens
            },
        }
        request = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                reply = json.loads(response.read())
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
            raise LLMError(f"Ollama request failed: {err}") from err

        if "message" not in reply:
            raise LLMError(f"Unexpected Ollama reply: {str(reply)[:200]}")

        # Translate back into the Bedrock Converse response shape
        return {
            "output": {"message": {"role": "assistant", "content": [{"text": reply["message"]["content"]}]}},
            "stopReason": "end_turn" if reply.get("done_reason", "stop") == "stop" else "max_tokens",
            "usage": {
                "inputTokens": reply.get("prompt_eval_count", 0),
                "outputTokens": reply.get("eval_count", 0),
            },
        }


def make_client(json_schema: dict | None = None):
    """Build the backend named by LLM_PROVIDER. Returns (client, model_id)."""
    provider = os.environ.get("LLM_PROVIDER", "bedrock").lower()

    if provider == "bedrock":
        import boto3

        client = boto3.client(
            "bedrock-runtime", region_name=os.environ.get("BEDROCK_REGION", DEFAULT_BEDROCK_REGION)
        )
        return client, os.environ.get("BEDROCK_MODEL_ID", DEFAULT_BEDROCK_MODEL)

    if provider == "ollama":
        client = OllamaClient(
            host=os.environ.get("OLLAMA_HOST", DEFAULT_OLLAMA_HOST), json_schema=json_schema
        )
        return client, os.environ.get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)

    raise ValueError(f"Unknown LLM_PROVIDER {provider!r}: use 'bedrock' or 'ollama'")
