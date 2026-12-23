"""Approval state in DynamoDB: one item per anomaly that needs a human decision.

  anomaly_id  "<date>#<service>"          (partition key)
  status      pending | approved | rejected
  action      stop | scale_down            (what the LLM proposed)
  increase, created_at, decided_by, decided_at
  dry_run_at / executed_at, last_mode, last_result   (written by the hard cap, #32)
  expires_at  epoch seconds: DynamoDB TTL deletes the item after 90 days (free)

Both writes are conditional, so state can only move pending -> approved/rejected
once, even if Slack delivers the same click twice or two people click together.
"""

import time
from datetime import datetime, timezone
from decimal import Decimal

from botocore.exceptions import ClientError

PENDING, APPROVED, REJECTED = "pending", "approved", "rejected"
TTL_DAYS = 90


def anomaly_id(anomaly: dict) -> str:
    return f"{anomaly['date']}#{anomaly['service']}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _is_condition_failure(err: ClientError) -> bool:
    return err.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"


class ApprovalStore:
    def __init__(self, table_name: str, table=None):
        if table is None:
            import boto3

            table = boto3.resource("dynamodb").Table(table_name)
        self.table = table

    def create_pending(self, anomaly: dict) -> str:
        """Record a new pending approval. Returns the item's status afterwards.

        "pending" means: post (or re-post) the Slack alert. Anything else means a
        human already decided, so a re-run must not ask again.
        """
        item = {
            "anomaly_id": anomaly_id(anomaly),
            "status": PENDING,
            "action": anomaly["verdict"]["action"],
            "service": anomaly["service"],
            "date": anomaly["date"],
            "increase": Decimal(str(anomaly["increase"])),   # DynamoDB numbers must be Decimal
            "created_at": _now(),
            "expires_at": int(time.time()) + TTL_DAYS * 86400,
        }
        try:
            self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(anomaly_id)")
            return PENDING
        except ClientError as err:
            if not _is_condition_failure(err):
                raise
        existing = self.table.get_item(Key={"anomaly_id": item["anomaly_id"]}).get("Item", {})
        return existing.get("status", PENDING)

    def decide(self, key: str, decision: str, user_id: str) -> tuple[bool, dict]:
        """Move pending -> approved/rejected. Returns (changed, item).

        changed=False means it was already decided (item shows by whom) or the
        anomaly is unknown (item is empty).
        """
        status = APPROVED if decision == "approve" else REJECTED
        try:
            result = self.table.update_item(
                Key={"anomaly_id": key},
                UpdateExpression="SET #s = :new, decided_by = :user, decided_at = :at",
                ConditionExpression="#s = :pending",            # only from pending, only once
                ExpressionAttributeNames={"#s": "status"},      # "status" is a reserved word
                ExpressionAttributeValues={":new": status, ":user": user_id, ":at": _now(), ":pending": PENDING},
                ReturnValues="ALL_NEW",
            )
            return True, result["Attributes"]
        except ClientError as err:
            if not _is_condition_failure(err):
                raise
        return False, self.table.get_item(Key={"anomaly_id": key}).get("Item", {})

    def get(self, key: str) -> dict:
        return self.table.get_item(Key={"anomaly_id": key}).get("Item", {})

    def record_run(self, key: str, enforce: bool, result: str) -> None:
        """Note a hard-cap run on an APPROVED item (dry_run_at or executed_at)."""
        self.table.update_item(
            Key={"anomaly_id": key},
            UpdateExpression="SET #t = :at, last_mode = :mode, last_result = :result",
            ConditionExpression="#s = :approved",       # never on a pending or rejected item
            ExpressionAttributeNames={"#s": "status", "#t": "executed_at" if enforce else "dry_run_at"},
            ExpressionAttributeValues={
                ":at": _now(),
                ":mode": "enforce" if enforce else "dry_run",
                ":result": result[:1000],
                ":approved": APPROVED,
            },
        )
