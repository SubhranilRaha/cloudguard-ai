"""Lambda entry point for CloudGuard AI's daily cost pull.

Runs once a day (EventBridge Scheduler, 9:00 am IST):
1. Pulls the last 30 days of cost by service from Cost Explorer ($0.01 per call)
2. Pulls the EstimatedCharges billing metric from CloudWatch
3. Flattens the Cost Explorer data into a daily-by-service table
4. Saves raw and processed JSON to the data bucket (DATA_BUCKET env variable)

Logs are JSON (configured on the function), so extra={...} fields become searchable keys.
"""

import json
import logging
import os
from datetime import date

import boto3

from cost_pull import fetch_cost_by_service, get_estimated_charges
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


def lambda_handler(event, context):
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

    summary = {
        "run_date": run_date,
        "days": len(clean["days"]),
        "services": len(clean["services"]),
        "estimated_days": sum(day["estimated"] for day in clean["days"]),
        "charges_points": len(charges),
    }
    logger.info("Cost pull complete", extra=summary)
    return {"status": "ok", **summary}