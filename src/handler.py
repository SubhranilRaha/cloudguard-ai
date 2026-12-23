"""Lambda entry point for CloudGuard AI's daily cost pull.

Runs once a day (EventBridge Scheduler, 9:00 am IST):
1. Pulls the last 30 days of cost by service from Cost Explorer ($0.01 per call)
2. Pulls the EstimatedCharges billing metric from CloudWatch
3. Flattens the Cost Explorer data into a daily-by-service table
4. Saves raw and processed JSON to the data bucket (DATA_BUCKET env variable)
5. Detects today's spend anomalies and asks Bedrock to explain each one,
   then saves the result as processed/anomalies_<date>.json
6. Posts one Slack alert per anomaly. The Slack token and channel come from
   Secrets Manager (SLACK_SECRET_ID env variable), only on days with anomalies.
   Anomalies that need approval are recorded as "pending" in DynamoDB first
   (APPROVALS_TABLE); one a human already decided is not posted again.

Test event {"action": "slack_test"} only posts a test message: no Cost Explorer
call, so it checks the secret, IAM and Slack for free. Add "with_buttons": true
to post a clearly labelled TEST alert with Approve / Reject buttons (for #30).

Logs are JSON (configured on the function), so extra={...} fields become searchable keys.
"""

import json
import logging
import os
import time
from datetime import date

import boto3

from app_secrets import get_secret_json
from approvals import PENDING, ApprovalStore
from cost_pull import fetch_cost_by_service, get_estimated_charges
from pipeline import analyse
from slack_notify import ACTIONS_NEEDING_APPROVAL, build_message, notify_anomalies, post_message
from transform import flatten

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Created once per container and reused across invocations (faster warm starts)
s3 = boto3.client("s3")


def put_json(bucket: str, key: str, data) -> None:
    """Write data to S3 as JSON."""
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=json.dumps(data, indent=2, default=str).encode("utf-8"),
        ContentType="application/json",
    )


def slack_config() -> dict | None:
    """Token and channel from Secrets Manager, or None if Slack isn't configured."""
    secret_id = os.environ.get("SLACK_SECRET_ID")
    if not secret_id:
        logger.warning("SLACK_SECRET_ID not set: no Slack alerts")
        return None
    return get_secret_json(secret_id)


TEST_ANOMALY = {
    "date": "TEST",  # replaced with TEST-<time> so each test alert is a new approval
    "service": "TEST alert (no real resource)",
    "amount": 9.99,
    "baseline": 1.00,
    "increase": 8.99,
    "method": "test",
    "estimated": False,
    "verdict": {
        "likely_cause": "This is a test message to check the approval buttons.",
        "risk": "low",
        "suggested_action": "Click Approve or Reject; nothing in AWS will change.",
        "action": "stop",
        "llm_ok": True,
    },
}


def approval_store() -> ApprovalStore | None:
    """The approvals table, or None if APPROVALS_TABLE isn't set."""
    name = os.environ.get("APPROVALS_TABLE")
    return ApprovalStore(name) if name else None


def alerts_to_post(anomalies: list[dict], store: ApprovalStore | None) -> list[dict]:
    """Record approval-needing anomalies as pending; drop ones already decided."""
    to_post = []
    for anomaly in anomalies:
        if store and anomaly["verdict"]["action"] in ACTIONS_NEEDING_APPROVAL:
            status = store.create_pending(anomaly)
            if status != PENDING:
                logger.info("Already decided, not asking again",
                            extra={"service": anomaly["service"], "status": status})
                continue
        to_post.append(anomaly)
    return to_post


def slack_test(with_buttons: bool = False) -> dict:
    """Post a test message to prove the secret, IAM and Slack all work."""
    slack = slack_config()
    if slack is None:
        return {"status": "error", "reason": "SLACK_SECRET_ID not set"}
    if with_buttons:
        anomaly = {**TEST_ANOMALY, "date": f"TEST-{int(time.time())}"}
        store = approval_store()
        if store:
            store.create_pending(anomaly)
        message = build_message(anomaly)
    else:
        message = {"text": ":white_check_mark: CloudGuard AI test: Lambda can post to this channel."}
    post_message(slack["bot_token"], slack["channel_id"], message)
    logger.info("Slack test message sent")
    return {"status": "ok", "slack_test": True}


def lambda_handler(event, context):
    if isinstance(event, dict) and event.get("action") == "slack_test":
        return slack_test(with_buttons=bool(event.get("with_buttons")))

    bucket = os.environ["DATA_BUCKET"]   # fail fast if the configuration is missing
    run_date = date.today().isoformat()  # Lambda runs in UTC; 9:00 IST is the same UTC date

    costs = fetch_cost_by_service()
    put_json(bucket, f"raw/cost_{run_date}.json", costs)
    if costs.get("NextPageToken"):
        logger.warning("Cost Explorer returned more pages; only the first was read")

    charges = get_estimated_charges()
    put_json(bucket, f"raw/charges_{run_date}.json", charges)

    clean = flatten(costs)
    put_json(bucket, f"processed/daily_costs_{run_date}.json", clean)

    result = analyse(clean)
    put_json(bucket, f"processed/anomalies_{run_date}.json", result)
    for anomaly in result["anomalies"]:
        logger.warning(
            "Spend anomaly",
            extra={
                "service": anomaly["service"],
                "increase": anomaly["increase"],
                "method": anomaly["method"],
                "risk": anomaly["verdict"]["risk"],
                "action": anomaly["verdict"]["action"],
                "llm_ok": anomaly["verdict"]["llm_ok"],
            },
        )

    # Alert last, after all data is safely in S3. A Slack failure raises, so the run
    # shows as failed (retries, then the dead-letter queue) instead of failing silently.
    slack_sent = 0
    if result["anomalies"]:
        slack = slack_config()
        if slack:
            to_post = alerts_to_post(result["anomalies"], approval_store())
            slack_sent = len(notify_anomalies({"anomalies": to_post}, slack["bot_token"], slack["channel_id"]))

    summary = {
        "run_date": run_date,
        "days": len(clean["days"]),
        "services": len(clean["services"]),
        "estimated_days": sum(day["estimated"] for day in clean["days"]),
        "charges_points": len(charges),
        "anomalies": result["anomaly_count"],
        "slack_sent": slack_sent,
    }
    logger.info("Cost pull complete", extra=summary)
    return {"status": "ok", **summary}
