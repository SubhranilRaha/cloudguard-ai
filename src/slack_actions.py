"""Lambda behind a Function URL: receives Slack button clicks (Approve / Reject).

Security: the Function URL is public (Slack can't sign AWS requests), so every
request must prove it came from Slack:
  1. X-Slack-Request-Timestamp is within 5 minutes (blocks replayed requests)
  2. X-Slack-Signature equals HMAC-SHA256("v0:<timestamp>:<raw body>", signing secret),
     compared in constant time
  3. optional allow-list of Slack user IDs who may approve (SLACK_APPROVERS)
Anything else gets 401/403 and is logged.

On a valid click it records the decision in DynamoDB (only if still pending,
so a decision can't be changed or made twice) and replaces the Slack message
so the buttons disappear. Approving
does not touch any AWS resource: the hard-cap step (#32) does that, dry-run first.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from app_secrets import get_secret_json
from approvals import ApprovalStore, anomaly_id

logger = logging.getLogger()
logger.setLevel(logging.INFO)

MAX_AGE_SECONDS = 300   # Slack's recommendation: reject requests older than 5 minutes


def respond(status: int, text: str = "") -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "text/plain"}, "body": text}


def raw_body(event: dict) -> str:
    """The exact bytes Slack signed. Function URLs may base64-encode the body."""
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    return body


def is_valid_signature(signing_secret: str, timestamp: str, body: str, signature: str, now: float | None = None) -> bool:
    """Slack request signing (v0). Returns False instead of raising on bad input."""
    if not timestamp or not signature:
        return False
    try:
        age = abs((now or time.time()) - int(timestamp))
    except ValueError:
        return False
    if age > MAX_AGE_SECONDS:
        return False

    base = f"v0:{timestamp}:{body}".encode("utf-8")
    expected = "v0=" + hmac.new(signing_secret.encode("utf-8"), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)   # constant time: no timing leaks


def parse_click(body: str) -> dict:
    """Slack sends form data with one field, payload=<JSON>."""
    payload = json.loads(urllib.parse.parse_qs(body)["payload"][0])
    action = payload["actions"][0]
    return {
        "decision": action["action_id"],                 # approve | reject
        "anomaly": json.loads(action["value"]),          # date, service, action, increase
        "user_id": payload["user"]["id"],
        "user_name": payload["user"].get("username") or payload["user"].get("name", ""),
        "response_url": payload["response_url"],
    }


def update_message(response_url: str, text: str) -> None:
    """Replace the original Slack message (buttons gone, decision shown)."""
    body = json.dumps({"replace_original": True, "text": text}).encode("utf-8")
    request = urllib.request.Request(
        response_url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        response.read()


def outcome_text(click: dict) -> str:
    a = click["anomaly"]
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if click["decision"] == "approve":
        return (
            f":white_check_mark: *Approved* by <@{click['user_id']}> at {when}: "
            f"*{a['action']}* for {a['service']} (anomaly on {a['date']}, +${a['increase']:.2f}). "
            "It runs as a dry-run first; the report follows in this channel."
        )
    return (
        f":x: *Rejected* by <@{click['user_id']}> at {when}: no action for "
        f"{a['service']} (anomaly on {a['date']}, +${a['increase']:.2f})."
    )


def approval_store() -> ApprovalStore | None:
    name = os.environ.get("APPROVALS_TABLE")
    return ApprovalStore(name) if name else None


def not_changed_text(item: dict) -> str:
    if not item:
        return (":warning: This alert isn't in the approvals table (too old, or sent before "
                "approvals were stored). No action taken.")
    return (f":information_source: Already *{item['status']}* by <@{item.get('decided_by', '?')}> "
            f"at {item.get('decided_at', '?')}. Nothing changed.")


def start_hard_cap(key: str) -> None:
    """Hand the approved item to the hard-cap Lambda (async: Slack needs an answer in 3 s)."""
    function = os.environ.get("HARD_CAP_FUNCTION")
    if not function:
        return
    import boto3

    boto3.client("lambda").invoke(
        FunctionName=function,
        InvocationType="Event",                       # fire and forget
        Payload=json.dumps({"anomaly_id": key}).encode("utf-8"),
    )


def lambda_handler(event, context):
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    body = raw_body(event)
    secret = get_secret_json(os.environ["SLACK_SECRET_ID"])

    if not is_valid_signature(
        secret["signing_secret"],
        headers.get("x-slack-request-timestamp", ""),
        body,
        headers.get("x-slack-signature", ""),
    ):
        logger.warning("Rejected request: bad or missing Slack signature",
                       extra={"source_ip": event.get("requestContext", {}).get("http", {}).get("sourceIp")})
        return respond(401, "invalid signature")

    try:
        click = parse_click(body)
    except (KeyError, IndexError, ValueError) as err:
        logger.warning("Signed request with an unexpected body", extra={"error": str(err)})
        return respond(400, "unexpected payload")

    if click["decision"] not in ("approve", "reject"):
        return respond(400, "unknown action")

    approvers = {u.strip() for u in os.environ.get("SLACK_APPROVERS", "").split(",") if u.strip()}
    if approvers and click["user_id"] not in approvers:
        logger.warning("Click from a user who is not an approver", extra={"user_id": click["user_id"]})
        return respond(403, "not an approver")

    store = approval_store()
    if store:
        changed, item = store.decide(anomaly_id(click["anomaly"]), click["decision"], click["user_id"])
        if not changed:
            logger.info("Click on an alert that is already decided or unknown",
                        extra={"user_id": click["user_id"], "status": item.get("status")})
            update_message(click["response_url"], not_changed_text(item))
            return respond(200)

    logger.info(
        "Approval decision",
        extra={
            "decision": click["decision"],
            "user_id": click["user_id"],
            "user_name": click["user_name"],
            **{f"anomaly_{k}": v for k, v in click["anomaly"].items()},
        },
    )
    update_message(click["response_url"], outcome_text(click))
    if click["decision"] == "approve" and store:
        start_hard_cap(anomaly_id(click["anomaly"]))
    return respond(200)
