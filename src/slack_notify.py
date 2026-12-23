"""Slack alert for each spend anomaly, with Approve / Reject buttons.

Buttons only appear when the LLM proposed a real action (stop or scale_down).
Approving never acts directly: the click goes to the approval endpoint (#30),
and the hard-cap step (#32) runs in dry-run first.

Uses urllib from the standard library (no slack_sdk dependency). The token is
passed in by the caller; it never lives in this file or in git.
"""

import json
import urllib.error
import urllib.request

POST_MESSAGE_URL = "https://slack.com/api/chat.postMessage"
ACTIONS_NEEDING_APPROVAL = {"stop", "scale_down"}
RISK_EMOJI = {"low": ":large_yellow_circle:", "medium": ":large_orange_circle:", "high": ":red_circle:"}


class SlackError(Exception):
    """Slack rejected the request or could not be reached."""


def button_value(anomaly: dict) -> str:
    """What the button carries back to us on click (Slack limit: 2000 characters)."""
    return json.dumps(
        {
            "date": anomaly["date"],
            "service": anomaly["service"],
            "action": anomaly["verdict"]["action"],
            "increase": anomaly["increase"],
        },
        separators=(",", ":"),
    )


def build_message(anomaly: dict) -> dict:
    """Block Kit message for one anomaly. Returns {"text": ..., "blocks": [...]}."""
    v = anomaly["verdict"]
    action = v["action"]
    risk_icon = RISK_EMOJI.get(v["risk"], ":white_circle:")
    fallback_text = (
        f"Spend anomaly: {anomaly['service']} on {anomaly['date']}, "
        f"+${anomaly['increase']:.2f} ({v['risk']} risk)"
    )

    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": ":rotating_light: AWS spend anomaly"}},
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Service*\n{anomaly['service']}"},
                {"type": "mrkdwn", "text": f"*Date*\n{anomaly['date']}"},
                {"type": "mrkdwn", "text": f"*Cost*\n${anomaly['amount']:.2f} (usual ${anomaly['baseline']:.2f})"},
                {"type": "mrkdwn", "text": f"*Increase*\n+${anomaly['increase']:.2f}"},
                {"type": "mrkdwn", "text": f"*Risk*\n{risk_icon} {v['risk']}"},
                {"type": "mrkdwn", "text": f"*Detected by*\n{anomaly['method']}"},
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Likely cause:* {v['likely_cause']}\n*Next step:* {v['suggested_action']}",
            },
        },
    ]

    notes = []
    if not v.get("llm_ok", True):
        notes.append(":warning: LLM verdict unavailable: check this one manually.")
    if anomaly.get("estimated"):
        notes.append("Cost for this day is still an estimate and may change.")

    if action in ACTIONS_NEEDING_APPROVAL:
        notes.append(f"Proposed action: *{action}*. Nothing happens unless you approve, and it runs as a dry-run first.")
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": " ".join(notes)}]})
        value = button_value(anomaly)
        blocks.append({
            "type": "actions",
            "block_id": "approval",
            "elements": [
                {
                    "type": "button",
                    "action_id": "approve",
                    "style": "primary",
                    "text": {"type": "plain_text", "text": "Approve"},
                    "value": value,
                    "confirm": {
                        "title": {"type": "plain_text", "text": "Approve this action?"},
                        "text": {"type": "mrkdwn", "text": f"*{action}* for {anomaly['service']} (dry-run first)."},
                        "confirm": {"type": "plain_text", "text": "Approve"},
                        "deny": {"type": "plain_text", "text": "Cancel"},
                    },
                },
                {
                    "type": "button",
                    "action_id": "reject",
                    "style": "danger",
                    "text": {"type": "plain_text", "text": "Reject"},
                    "value": value,
                },
            ],
        })
    else:
        notes.append("No automatic action proposed: review it manually.")
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": " ".join(notes)}]})

    return {"text": fallback_text, "blocks": blocks}


def post_message(token: str, channel: str, message: dict, timeout: int = 10) -> str:
    """Send one message with chat.postMessage. Returns its timestamp (Slack's message ID)."""
    body = json.dumps({"channel": channel, **message}).encode("utf-8")
    request = urllib.request.Request(
        POST_MESSAGE_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            reply = json.loads(response.read())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
        raise SlackError(f"Slack request failed: {err}") from err

    # Slack answers HTTP 200 even for errors; the real result is the "ok" field
    if not reply.get("ok"):
        raise SlackError(f"Slack error: {reply.get('error', 'unknown')}")
    return reply["ts"]


def notify_anomalies(result: dict, token: str, channel: str, poster=post_message) -> list[str]:
    """One Slack message per anomaly. No anomalies means no message (no daily noise)."""
    return [poster(token, channel, build_message(a)) for a in result["anomalies"]]
