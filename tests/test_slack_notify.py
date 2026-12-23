"""Tests for src/slack_notify.py. No real Slack calls: urlopen and the poster are faked."""

import io
import json

import pytest

import slack_notify
from slack_notify import SlackError, build_message, notify_anomalies, post_message
from test_verdict import ANOMALY, GOOD_REPLY

STOP = {**ANOMALY, "verdict": {**GOOD_REPLY, "llm_ok": True}}                       # action: stop
INVESTIGATE = {**ANOMALY, "verdict": {**GOOD_REPLY, "action": "investigate", "llm_ok": True}}
FALLBACK = {**ANOMALY, "verdict": {**GOOD_REPLY, "action": "investigate", "llm_ok": False}}


def block_types(message):
    return [b["type"] for b in message["blocks"]]


def test_stop_action_gets_approve_and_reject_buttons():
    message = build_message(STOP)
    actions = message["blocks"][-1]
    assert actions["type"] == "actions"
    assert [e["action_id"] for e in actions["elements"]] == ["approve", "reject"]


def test_button_value_carries_what_the_approval_needs():
    value = json.loads(build_message(STOP)["blocks"][-1]["elements"][0]["value"])
    assert value == {"date": ANOMALY["date"], "service": ANOMALY["service"], "action": "stop", "increase": ANOMALY["increase"]}
    assert len(json.dumps(value)) < 2000                   # Slack's limit for a button value


def test_approve_asks_for_confirmation():
    approve = build_message(STOP)["blocks"][-1]["elements"][0]
    assert "confirm" in approve


def test_investigate_has_no_buttons():
    assert "actions" not in block_types(build_message(INVESTIGATE))


def test_fallback_verdict_is_flagged():
    context = build_message(FALLBACK)["blocks"][-1]["elements"][0]["text"]
    assert "LLM verdict unavailable" in context


def test_fallback_text_for_notifications():
    text = build_message(STOP)["text"]
    assert ANOMALY["service"] in text and "+$7.20" in text


class FakeHTTPResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_post_message_sends_token_and_channel(monkeypatch):
    sent = []

    def fake_urlopen(request, timeout):
        sent.append(request)
        return FakeHTTPResponse(json.dumps({"ok": True, "ts": "1702.0001"}).encode())

    monkeypatch.setattr(slack_notify.urllib.request, "urlopen", fake_urlopen)
    ts = post_message("xoxb-test", "C123", build_message(STOP))

    assert ts == "1702.0001"
    assert sent[0].get_header("Authorization") == "Bearer xoxb-test"
    assert json.loads(sent[0].data)["channel"] == "C123"


def test_slack_error_is_raised(monkeypatch):
    def fake_urlopen(request, timeout):
        return FakeHTTPResponse(json.dumps({"ok": False, "error": "not_in_channel"}).encode())

    monkeypatch.setattr(slack_notify.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(SlackError, match="not_in_channel"):
        post_message("xoxb-test", "C123", build_message(STOP))


def test_one_message_per_anomaly_and_none_when_quiet():
    calls = []

    def poster(token, channel, message):
        calls.append(message)
        return str(len(calls))

    assert notify_anomalies({"anomalies": []}, "t", "c", poster=poster) == []
    assert notify_anomalies({"anomalies": [STOP, INVESTIGATE]}, "t", "c", poster=poster) == ["1", "2"]
