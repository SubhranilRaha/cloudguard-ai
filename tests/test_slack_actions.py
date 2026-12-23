"""Tests for src/slack_actions.py: signature checks and click handling, no network."""

import hashlib
import hmac
import json
import time
import urllib.parse

import pytest

import slack_actions
from slack_actions import is_valid_signature, lambda_handler

SIGNING_SECRET = "test-signing-secret"
SECRET = {"bot_token": "xoxb-test", "channel_id": "C123", "signing_secret": SIGNING_SECRET}
VALUE = {"date": "2026-12-10", "service": "EC2", "action": "stop", "increase": 7.16}


def sign(body: str, timestamp: str, secret: str = SIGNING_SECRET) -> str:
    base = f"v0:{timestamp}:{body}".encode()
    return "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()


def click_body(action_id="approve", user_id="U111") -> str:
    payload = {
        "type": "block_actions",
        "user": {"id": user_id, "username": "subhranil"},
        "response_url": "https://hooks.slack.com/actions/T/1/abc",
        "actions": [{"action_id": action_id, "value": json.dumps(VALUE)}],
    }
    return urllib.parse.urlencode({"payload": json.dumps(payload)})


def event(body: str, timestamp: str | None = None, signature: str | None = None) -> dict:
    ts = timestamp or str(int(time.time()))
    return {
        "headers": {
            "X-Slack-Request-Timestamp": ts,
            "X-Slack-Signature": signature if signature is not None else sign(body, ts),
        },
        "body": body,
        "isBase64Encoded": False,
    }


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv("SLACK_SECRET_ID", "cloudguard-ai/dev/slack")
    monkeypatch.delenv("SLACK_APPROVERS", raising=False)
    monkeypatch.setattr(slack_actions, "get_secret_json", lambda sid: SECRET)
    updates = []
    monkeypatch.setattr(slack_actions, "update_message", lambda url, text: updates.append(text))
    return updates


def test_valid_signature_passes():
    ts = str(int(time.time()))
    assert is_valid_signature(SIGNING_SECRET, ts, "body", sign("body", ts))


def test_wrong_secret_fails():
    ts = str(int(time.time()))
    assert not is_valid_signature(SIGNING_SECRET, ts, "body", sign("body", ts, "other-secret"))


def test_tampered_body_fails():
    ts = str(int(time.time()))
    assert not is_valid_signature(SIGNING_SECRET, ts, "body-changed", sign("body", ts))


def test_old_request_is_rejected_even_if_signed():
    old = str(int(time.time()) - 600)
    assert not is_valid_signature(SIGNING_SECRET, old, "body", sign("body", old))


def test_missing_or_garbage_headers_fail():
    assert not is_valid_signature(SIGNING_SECRET, "", "body", "")
    assert not is_valid_signature(SIGNING_SECRET, "not-a-number", "body", "v0=abc")


def test_approve_click_updates_message(setup):
    response = lambda_handler(event(click_body("approve")), None)
    assert response["statusCode"] == 200
    assert "Approved" in setup[0] and "stop" in setup[0] and "dry-run" in setup[0]


def test_reject_click_updates_message(setup):
    assert lambda_handler(event(click_body("reject")), None)["statusCode"] == 200
    assert "Rejected" in setup[0]


def test_unsigned_request_gets_401_and_no_update(setup):
    response = lambda_handler(event(click_body(), signature="v0=forged"), None)
    assert response["statusCode"] == 401
    assert setup == []


def test_base64_body_is_decoded(setup):
    import base64
    body = click_body()
    ev = event(body)
    ev["body"] = base64.b64encode(body.encode()).decode()
    ev["isBase64Encoded"] = True
    assert lambda_handler(ev, None)["statusCode"] == 200


def test_non_approver_gets_403(setup, monkeypatch):
    monkeypatch.setenv("SLACK_APPROVERS", "U999")
    response = lambda_handler(event(click_body(user_id="U111")), None)
    assert response["statusCode"] == 403
    assert setup == []


def test_signed_but_malformed_body_gets_400(setup):
    assert lambda_handler(event("payload=not-json"), None)["statusCode"] == 400


def test_decision_is_stored_once(setup, monkeypatch):
    from approvals import ApprovalStore
    from test_approvals import FakeTable

    store = ApprovalStore("t", table=FakeTable())
    store.create_pending({**VALUE, "verdict": {"action": "stop"}})
    monkeypatch.setattr(slack_actions, "approval_store", lambda: store)

    assert lambda_handler(event(click_body("approve", "U1")), None)["statusCode"] == 200
    assert lambda_handler(event(click_body("reject", "U2")), None)["statusCode"] == 200

    item = store.table.items["2026-12-10#EC2"]
    assert item["status"] == "approved" and item["decided_by"] == "U1"
    assert "Approved" in setup[0] and "Already *approved*" in setup[1]


def test_unknown_alert_is_reported(setup, monkeypatch):
    from approvals import ApprovalStore
    from test_approvals import FakeTable

    monkeypatch.setattr(slack_actions, "approval_store", lambda: ApprovalStore("t", table=FakeTable()))
    assert lambda_handler(event(click_body()), None)["statusCode"] == 200
    assert "isn't in the approvals table" in setup[0]


def test_approve_starts_hard_cap_but_reject_does_not(setup, monkeypatch):
    from approvals import ApprovalStore
    from test_approvals import FakeTable

    store = ApprovalStore("t", table=FakeTable())
    store.create_pending({**VALUE, "verdict": {"action": "stop"}})
    store.create_pending({**VALUE, "service": "S3", "verdict": {"action": "stop"}})
    monkeypatch.setattr(slack_actions, "approval_store", lambda: store)
    started = []
    monkeypatch.setattr(slack_actions, "start_hard_cap", started.append)

    lambda_handler(event(click_body("approve")), None)
    assert started == ["2026-12-10#EC2"]

    payload_reject = click_body("reject").replace("EC2", "S3")
    lambda_handler(event(payload_reject), None)
    assert started == ["2026-12-10#EC2"]
