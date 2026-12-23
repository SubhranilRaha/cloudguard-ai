"""Tests for src/approvals.py with an in-memory fake DynamoDB table."""

from botocore.exceptions import ClientError

from approvals import APPROVED, PENDING, REJECTED, ApprovalStore, anomaly_id
from test_verdict import ANOMALY, GOOD_REPLY

STOP = {**ANOMALY, "verdict": {**GOOD_REPLY, "llm_ok": True}}


def condition_failed():
    return ClientError({"Error": {"Code": "ConditionalCheckFailedException", "Message": "x"}}, "Op")


class FakeTable:
    """Just enough of boto3's DynamoDB Table to check the conditional writes."""

    def __init__(self):
        self.items = {}

    def put_item(self, Item, ConditionExpression):
        if Item["anomaly_id"] in self.items:
            raise condition_failed()
        self.items[Item["anomaly_id"]] = dict(Item)

    def get_item(self, Key):
        item = self.items.get(Key["anomaly_id"])
        return {"Item": dict(item)} if item else {}

    def update_item(self, Key, ExpressionAttributeValues, ExpressionAttributeNames=None, **kwargs):
        item = self.items.get(Key["anomaly_id"])
        values = ExpressionAttributeValues
        if ":approved" in values:                       # record_run
            if not item or item["status"] != values[":approved"]:
                raise condition_failed()
            item.update({ExpressionAttributeNames["#t"]: values[":at"],
                         "last_mode": values[":mode"], "last_result": values[":result"]})
            return {"Attributes": dict(item)}
        if not item or item["status"] != values[":pending"]:
            raise condition_failed()
        item.update(status=ExpressionAttributeValues[":new"],
                    decided_by=ExpressionAttributeValues[":user"],
                    decided_at=ExpressionAttributeValues[":at"])
        return {"Attributes": dict(item)}


def store():
    return ApprovalStore("test", table=FakeTable())


def test_new_anomaly_is_pending_with_ttl():
    s = store()
    assert s.create_pending(STOP) == PENDING
    item = s.table.items[anomaly_id(STOP)]
    assert item["action"] == "stop" and item["expires_at"] > 0


def test_rerun_while_pending_reposts():
    s = store()
    s.create_pending(STOP)
    assert s.create_pending(STOP) == PENDING          # same day, retry: still ask


def test_rerun_after_decision_does_not_ask_again():
    s = store()
    s.create_pending(STOP)
    s.decide(anomaly_id(STOP), "approve", "U1")
    assert s.create_pending(STOP) == APPROVED


def test_approve_once():
    s = store()
    s.create_pending(STOP)
    changed, item = s.decide(anomaly_id(STOP), "approve", "U1")
    assert changed and item["status"] == APPROVED and item["decided_by"] == "U1"


def test_second_click_does_not_change_the_decision():
    s = store()
    s.create_pending(STOP)
    s.decide(anomaly_id(STOP), "reject", "U1")
    changed, item = s.decide(anomaly_id(STOP), "approve", "U2")
    assert not changed
    assert item["status"] == REJECTED and item["decided_by"] == "U1"


def test_unknown_anomaly():
    changed, item = store().decide("nope#nothing", "approve", "U1")
    assert not changed and item == {}


def test_record_run_only_on_approved():
    import pytest
    s = store()
    s.create_pending(STOP)
    key = anomaly_id(STOP)
    with pytest.raises(ClientError):
        s.record_run(key, enforce=False, result="x")          # still pending
    s.decide(key, "approve", "U1")
    s.record_run(key, enforce=False, result="would stop i-1")
    item = s.get(key)
    assert item["last_mode"] == "dry_run" and "dry_run_at" in item and "executed_at" not in item
