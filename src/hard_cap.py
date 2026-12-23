"""Hard cap: carry out an APPROVED action, in dry-run unless enforce is switched on.

Invoked asynchronously by slack_actions after an Approve click, with
{"anomaly_id": "<date>#<service>"}. It never trusts the caller: it re-reads the
item and only acts if its status is "approved".

Scope guards (layered):
  1. Only resources tagged CloudGuard=allow are ever considered (opt-in).
  2. HARD_CAP_MODE=dry_run (the default) changes nothing. For EC2 it still calls
     StopInstances with DryRun=True, which proves IAM would allow the real stop.
  3. TEST alerts always run as dry-run, even if enforce is on.
  4. The IAM role can only stop instances and resize Auto Scaling groups that
     carry the CloudGuard=allow tag (aws:ResourceTag condition), so even a bug
     can't touch anything else.
Supported today: EC2 "stop" (running instances) and "scale_down" (Auto Scaling
groups down to their minimum size). Anything else is reported for manual review.
"""

import logging
import os

from botocore.exceptions import ClientError

from app_secrets import get_secret_json
from approvals import APPROVED, ApprovalStore
from slack_notify import post_message

logger = logging.getLogger()
logger.setLevel(logging.INFO)

TAG_KEY, TAG_VALUE = "CloudGuard", "allow"
EC2_SERVICE = "Amazon Elastic Compute Cloud - Compute"


def find_running_instances(ec2) -> list[dict]:
    """Running EC2 instances that opted in with CloudGuard=allow."""
    found = []
    paginator = ec2.get_paginator("describe_instances")
    for page in paginator.paginate(Filters=[
        {"Name": f"tag:{TAG_KEY}", "Values": [TAG_VALUE]},
        {"Name": "instance-state-name", "Values": ["running"]},
    ]):
        for reservation in page["Reservations"]:
            for inst in reservation["Instances"]:
                name = next((t["Value"] for t in inst.get("Tags", []) if t["Key"] == "Name"), "")
                found.append({"id": inst["InstanceId"], "type": inst["InstanceType"], "name": name})
    return found


def find_scalable_groups(asg) -> list[dict]:
    """Opted-in Auto Scaling groups that are above their minimum size."""
    found = []
    paginator = asg.get_paginator("describe_auto_scaling_groups")
    for page in paginator.paginate(Filters=[{"Name": f"tag:{TAG_KEY}", "Values": [TAG_VALUE]}]):
        for group in page["AutoScalingGroups"]:
            if group["DesiredCapacity"] > group["MinSize"]:
                found.append({"name": group["AutoScalingGroupName"],
                              "from": group["DesiredCapacity"], "to": group["MinSize"]})
    return found


def stop_instances(ec2, instances: list[dict], enforce: bool) -> list[str]:
    if not instances:
        return ["No running EC2 instances tagged CloudGuard=allow: nothing to stop."]
    ids = [i["id"] for i in instances]
    labels = ", ".join(f"{i['id']} ({i['type']}{', ' + i['name'] if i['name'] else ''})" for i in instances)
    try:
        ec2.stop_instances(InstanceIds=ids, DryRun=not enforce)
        return [f"Stopped {labels}."]
    except ClientError as err:
        code = err.response["Error"]["Code"]
        if code == "DryRunOperation":                   # AWS: "would have succeeded"
            return [f"Dry-run: would stop {labels}. IAM check passed (DryRunOperation)."]
        if code == "UnauthorizedOperation":
            return [f"Not permitted to stop {labels} (check the CloudGuard=allow tag)."]
        raise


def scale_down_groups(asg, groups: list[dict], enforce: bool) -> list[str]:
    if not groups:
        return ["No Auto Scaling groups tagged CloudGuard=allow above their minimum: nothing to scale down."]
    lines = []
    for g in groups:
        if enforce:
            asg.set_desired_capacity(AutoScalingGroupName=g["name"], DesiredCapacity=g["to"], HonorCooldown=False)
            lines.append(f"Scaled {g['name']} from {g['from']} to {g['to']}.")
        else:
            lines.append(f"Dry-run: would scale {g['name']} from {g['from']} to {g['to']}.")
    return lines


def run(item: dict, ec2, asg, enforce: bool) -> list[str]:
    """What to do for one approved item. Returns human-readable result lines."""
    is_test = str(item.get("date", "")).startswith("TEST")
    service = EC2_SERVICE if is_test else item.get("service")   # TEST alerts exercise the EC2 path
    action = item.get("action")

    if service != EC2_SERVICE or action not in ("stop", "scale_down"):
        return [f"No automatic {action} for {service} yet: review it manually."]
    if action == "stop":
        return stop_instances(ec2, find_running_instances(ec2), enforce)
    return scale_down_groups(asg, find_scalable_groups(asg), enforce)


def lambda_handler(event, context, clients=None):
    key = event["anomaly_id"]
    store = ApprovalStore(os.environ["APPROVALS_TABLE"])
    item = store.get(key)
    if item.get("status") != APPROVED:                  # never trust the caller
        logger.warning("Hard cap called for an item that isn't approved",
                       extra={"anomaly_id": key, "status": item.get("status")})
        return {"status": "skipped", "reason": "not approved"}

    is_test = str(item.get("date", "")).startswith("TEST")
    enforce = os.environ.get("HARD_CAP_MODE", "dry_run") == "enforce" and not is_test

    if clients is None:
        import boto3

        clients = (boto3.client("ec2"), boto3.client("autoscaling"))
    ec2, asg = clients

    lines = run(item, ec2, asg, enforce)
    mode = "ENFORCE" if enforce else "DRY-RUN"
    logger.info("Hard cap run", extra={"anomaly_id": key, "mode": mode, "result": lines})
    store.record_run(key, enforce, " ".join(lines))

    secret_id = os.environ.get("SLACK_SECRET_ID")
    if secret_id:
        slack = get_secret_json(secret_id)
        icon = ":rotating_light:" if enforce else ":test_tube:"
        text = f"{icon} *Hard cap ({mode})* for {item.get('service')} ({item.get('date')}):\n" + "\n".join(f"• {line}" for line in lines)
        post_message(slack["bot_token"], slack["channel_id"], {"text": text})

    return {"status": "ok", "mode": mode, "result": lines}
