"""Tests for src/handler.py and src/app_secrets.py: every AWS and Slack call is faked."""

import json
from unittest import mock

import pytest

import app_secrets
import handler
from pipeline import analyse as real_analyse
from test_pipeline import month
from test_verdict import GOOD_REPLY, FakeBedrock

SECRET = {"bot_token": "xoxb-test", "channel_id": "C123"}


class FakeSecretsManager:
    def __init__(self):
        self.calls = 0

    def get_secret_value(self, SecretId):
        self.calls += 1
        return {"SecretString": json.dumps(SECRET)}


@pytest.fixture(autouse=True)
def fresh_cache():
    app_secrets.clear_cache()
    yield
    app_secrets.clear_cache()


@pytest.fixture
def fake_run(monkeypatch):
    """Replace S3, Cost Explorer, CloudWatch, Bedrock and Slack with fakes."""
    monkeypatch.setenv("DATA_BUCKET", "test-bucket")
    monkeypatch.setenv("SLACK_SECRET_ID", "cloudguard-ai/dev/slack")
    monkeypatch.setattr(handler, "s3", mock.Mock())
    monkeypatch.setattr(handler, "fetch_cost_by_service", lambda: {})
    monkeypatch.setattr(handler, "get_estimated_charges", lambda: [])
    monkeypatch.setattr(handler, "get_secret_json", lambda sid: SECRET)

    posted = []
    monkeypatch.setattr(handler, "notify_anomalies", lambda result, token, channel: posted.append((token, channel)) or ["ts"] * len(result["anomalies"]))
    monkeypatch.setattr(handler, "post_message", lambda token, channel, message: posted.append((token, channel, message)) or "ts")

    def use(data):
        monkeypatch.setattr(handler, "flatten", lambda costs: data)
        fake = FakeBedrock(json.dumps(GOOD_REPLY))
        monkeypatch.setattr(handler, "analyse", lambda d: real_analyse(d, client=fake, model_id="m"))
    return use, posted


def test_spike_day_posts_to_slack(fake_run):
    use, posted = fake_run
    use(month(spike_index=29))
    result = handler.lambda_handler({}, None)
    assert result["anomalies"] == 1
    assert result["slack_sent"] == 1
    assert posted[0] == ("xoxb-test", "C123")


def test_quiet_day_sends_nothing(fake_run):
    use, posted = fake_run
    use(month())
    result = handler.lambda_handler({}, None)
    assert result["slack_sent"] == 0
    assert posted == []


def test_anomalies_saved_before_slack(fake_run):
    use, _ = fake_run
    use(month(spike_index=29))
    handler.lambda_handler({}, None)
    keys = [c.kwargs["Key"] for c in handler.s3.put_object.call_args_list]
    assert any(k.startswith("processed/anomalies_") for k in keys)


def test_slack_test_event_skips_cost_explorer(fake_run, monkeypatch):
    _, posted = fake_run
    monkeypatch.setattr(handler, "fetch_cost_by_service", mock.Mock(side_effect=AssertionError("no CE call")))
    assert handler.lambda_handler({"action": "slack_test"}, None)["status"] == "ok"
    assert posted[0][:2] == ("xoxb-test", "C123")


def test_no_secret_configured_means_no_alert(fake_run, monkeypatch):
    use, posted = fake_run
    monkeypatch.delenv("SLACK_SECRET_ID")
    use(month(spike_index=29))
    assert handler.lambda_handler({}, None)["slack_sent"] == 0
    assert posted == []


def test_secret_is_fetched_once_per_container():
    fake = FakeSecretsManager()
    assert app_secrets.get_secret_json("s", client=fake) == SECRET
    assert app_secrets.get_secret_json("s", client=fake) == SECRET
    assert fake.calls == 1


def test_decided_anomaly_is_not_posted_again(fake_run, monkeypatch):
    from approvals import ApprovalStore
    from test_approvals import FakeTable

    use, posted = fake_run
    data = month(spike_index=29)
    use(data)
    store = ApprovalStore("t", table=FakeTable())
    monkeypatch.setattr(handler, "approval_store", lambda: store)

    first = handler.lambda_handler({}, None)              # GOOD_REPLY proposes "stop"
    assert first["slack_sent"] == 1
    key = next(iter(store.table.items))
    store.decide(key, "reject", "U1")

    second = handler.lambda_handler({}, None)             # retry or re-run the same day
    assert second["slack_sent"] == 0
