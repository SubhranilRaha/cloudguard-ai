"""Tests for src/llm_clients.py: the Ollama adapter and backend selection.

urllib.request.urlopen is replaced with a fake, so no Ollama server is needed.
"""

import io
import json
import urllib.error

import pytest

import llm_clients
from llm_clients import LLMError, OllamaClient, make_client
from test_verdict import ANOMALY, GOOD_REPLY
from verdict import Verdict, get_verdict

SYSTEM = [{"text": "You are a cost analyst."}]
MESSAGES = [{"role": "user", "content": [{"text": "Explain this."}]}]


class FakeHTTPResponse(io.BytesIO):
    """What urlopen returns: readable bytes, usable in a with-block."""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def fake_urlopen(reply: dict, sent: list):
    def _urlopen(request, timeout):
        sent.append(json.loads(request.data))
        return FakeHTTPResponse(json.dumps(reply).encode("utf-8"))
    return _urlopen


def ollama_reply(content: str) -> dict:
    return {
        "model": "llama3.2:3b",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 150,
        "eval_count": 70,
    }


def test_request_is_translated_to_ollama(monkeypatch):
    sent = []
    monkeypatch.setattr(llm_clients.urllib.request, "urlopen", fake_urlopen(ollama_reply("{}"), sent))
    schema = Verdict.model_json_schema()

    OllamaClient(json_schema=schema).converse(
        modelId="llama3.2:3b", system=SYSTEM, messages=MESSAGES,
        inferenceConfig={"maxTokens": 400, "temperature": 0.2},
    )

    body = sent[0]
    assert body["model"] == "llama3.2:3b"
    assert body["stream"] is False
    assert body["format"] == schema                       # reply constrained to our schema
    assert body["messages"][0] == {"role": "system", "content": "You are a cost analyst."}
    assert body["messages"][1] == {"role": "user", "content": "Explain this."}
    assert body["options"] == {"temperature": 0.2, "num_predict": 400}


def test_reply_is_translated_to_converse_shape(monkeypatch):
    monkeypatch.setattr(llm_clients.urllib.request, "urlopen", fake_urlopen(ollama_reply("hi"), []))
    response = OllamaClient().converse(modelId="m", messages=MESSAGES)

    assert response["output"]["message"]["content"][0]["text"] == "hi"
    assert response["usage"] == {"inputTokens": 150, "outputTokens": 70}
    assert response["stopReason"] == "end_turn"


def test_ollama_not_running_raises_llm_error(monkeypatch):
    def refuse(request, timeout):
        raise urllib.error.URLError("Connection refused")
    monkeypatch.setattr(llm_clients.urllib.request, "urlopen", refuse)

    with pytest.raises(LLMError):
        OllamaClient().converse(modelId="m", messages=MESSAGES)


def test_full_verdict_through_ollama(monkeypatch):
    monkeypatch.setattr(
        llm_clients.urllib.request, "urlopen", fake_urlopen(ollama_reply(json.dumps(GOOD_REPLY)), [])
    )
    verdict = get_verdict(ANOMALY, OllamaClient(), "llama3.2:3b")
    assert verdict["llm_ok"] is True
    assert verdict["action"] == "stop"


def test_ollama_down_gives_fallback_verdict(monkeypatch):
    def refuse(request, timeout):
        raise urllib.error.URLError("Connection refused")
    monkeypatch.setattr(llm_clients.urllib.request, "urlopen", refuse)

    verdict = get_verdict(ANOMALY, OllamaClient(), "llama3.2:3b")
    assert verdict["llm_ok"] is False


def test_make_client_picks_ollama(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:3b")
    client, model = make_client()
    assert isinstance(client, OllamaClient)
    assert model == "qwen2.5:3b"


def test_make_client_rejects_unknown_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(ValueError):
        make_client()
