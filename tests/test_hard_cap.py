"""Tests for src/hard_cap.py with fake EC2, Auto Scaling and DynamoDB. Nothing real is touched."""

import pytest
from botocore.exceptions import ClientError

import hard_cap
from approvals import ApprovalStore, anomaly_id
from hard_cap import EC2_SERVICE, lambda_handler
from test_approvals import FakeTable


def client_error(code):
    return ClientError({"Error": {"Code": code, "Message": code}}, "Op")


class FakePaginator:
    def __init__(self, pages):
        self.pages = pages
        self.filters = None

    def paginate(self, Filters):
        self.filters = Filters
        return self.pages


class FakeEC2:
    def __init__(self, instances, allowed=True):
        self.paginator = FakePaginator([{"Reservations": [{"Instances": instances}]}])
        self.allowed = allowed
        self.stop_calls = []

    def get_paginator(self, name):
        return self.paginator

    def stop_instances(self, InstanceIds, DryRun):
        self.stop_calls.append((InstanceIds, DryRun))
        if not self.allowed:
            raise client_error("UnauthorizedOperation")
        if DryRun:
            raise client_error("DryRunOperation")      # what AWS does when a dry run would succeed
        return {}


class FakeASG:
    def __init__(self, groups):
        self.paginator = FakePaginator([{"AutoScalingGroups": groups}])
        self.set_calls = []

    def get_paginator(self, name):
        return self.paginator

    def set_desired_capacity(self, **kwargs):
        self.set_calls.append(kwargs)


INSTANCE = {"InstanceId": "i-0abc", "InstanceType": "t3.micro", "Tags": [{"Key": "Name", "Value": "demo"}]}
GROUP = {"AutoScalingGroupName": "web", "DesiredCapacity": 4, "MinSize": 1}


def approved_store(action="stop", date="2026-12-13", service=EC2_SERVICE):
    store = ApprovalStore("t", table=FakeTable())
    anomaly = {"date": date, "service": service, "increase": 7.0, "verdict": {"action": action}}
    store.create_pending(anomaly)
    store.decide(anomaly_id(anomaly), "approve", "U1")
    return store, anomaly_id(anomaly)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("APPROVALS_TABLE", "t")
    monkeypatch.delenv("SLACK_SECRET_ID", raising=False)
    monkeypatch.delenv("HARD_CAP_MODE", raising=False)

    def use(store):
        monkeypatch.setattr(hard_cap, "ApprovalStore", lambda name: store)
    return use


def test_default_is_dry_run_and_changes_nothing(env):
    store, key = approved_store()
    env(store)
    ec2 = FakeEC2([INSTANCE])
    result = lambda_handler({"anomaly_id": key}, None, clients=(ec2, FakeASG([])))

    assert result["mode"] == "DRY-RUN"
    assert ec2.stop_calls == [(["i-0abc"], True)]          # DryRun=True only
    assert "would stop i-0abc" in result["result"][0]
    assert store.get(key)["last_mode"] == "dry_run"


def test_only_opted_in_running_instances_are_looked_up(env):
    store, key = approved_store()
    env(store)
    ec2 = FakeEC2([INSTANCE])
    lambda_handler({"anomaly_id": key}, None, clients=(ec2, FakeASG([])))
    assert {"Name": "tag:CloudGuard", "Values": ["allow"]} in ec2.paginator.filters
    assert {"Name": "instance-state-name", "Values": ["running"]} in ec2.paginator.filters


def test_enforce_really_stops(env, monkeypatch):
    monkeypatch.setenv("HARD_CAP_MODE", "enforce")
    store, key = approved_store()
    env(store)
    ec2 = FakeEC2([INSTANCE])
    result = lambda_handler({"anomaly_id": key}, None, clients=(ec2, FakeASG([])))
    assert result["mode"] == "ENFORCE"
    assert ec2.stop_calls == [(["i-0abc"], False)]
    assert "executed_at" in store.get(key)


def test_test_alerts_never_enforce(env, monkeypatch):
    monkeypatch.setenv("HARD_CAP_MODE", "enforce")
    store, key = approved_store(date="TEST-123", service="TEST alert (no real resource)")
    env(store)
    ec2 = FakeEC2([INSTANCE])
    result = lambda_handler({"anomaly_id": key}, None, clients=(ec2, FakeASG([])))
    assert result["mode"] == "DRY-RUN"
    assert ec2.stop_calls == [(["i-0abc"], True)]


def test_not_approved_is_refused(env):
    store = ApprovalStore("t", table=FakeTable())
    anomaly = {"date": "d", "service": EC2_SERVICE, "increase": 1.0, "verdict": {"action": "stop"}}
    store.create_pending(anomaly)                       # still pending
    env(store)
    ec2 = FakeEC2([INSTANCE])
    result = lambda_handler({"anomaly_id": anomaly_id(anomaly)}, None, clients=(ec2, FakeASG([])))
    assert result["status"] == "skipped"
    assert ec2.stop_calls == []


def test_nothing_tagged_means_nothing_to_do(env):
    store, key = approved_store()
    env(store)
    result = lambda_handler({"anomaly_id": key}, None, clients=(FakeEC2([]), FakeASG([])))
    assert "nothing to stop" in result["result"][0]


def test_iam_refusal_is_reported(env):
    store, key = approved_store()
    env(store)
    result = lambda_handler({"anomaly_id": key}, None, clients=(FakeEC2([INSTANCE], allowed=False), FakeASG([])))
    assert "Not permitted" in result["result"][0]


def test_scale_down_dry_run_and_enforce(env, monkeypatch):
    store, key = approved_store(action="scale_down")
    env(store)
    asg = FakeASG([GROUP, {"AutoScalingGroupName": "at-min", "DesiredCapacity": 1, "MinSize": 1}])
    result = lambda_handler({"anomaly_id": key}, None, clients=(FakeEC2([]), asg))
    assert result["result"] == ["Dry-run: would scale web from 4 to 1."]
    assert asg.set_calls == []

    monkeypatch.setenv("HARD_CAP_MODE", "enforce")
    lambda_handler({"anomaly_id": key}, None, clients=(FakeEC2([]), asg))
    assert asg.set_calls == [{"AutoScalingGroupName": "web", "DesiredCapacity": 1, "HonorCooldown": False}]


def test_unsupported_service_goes_to_manual_review(env):
    store, key = approved_store(service="Amazon Simple Storage Service")
    env(store)
    ec2 = FakeEC2([INSTANCE])
    result = lambda_handler({"anomaly_id": key}, None, clients=(ec2, FakeASG([])))
    assert "review it manually" in result["result"][0]
    assert ec2.stop_calls == []
