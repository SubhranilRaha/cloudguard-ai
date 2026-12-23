"""Pull AWS cost data for CloudGuard AI.

1. Cost Explorer: the last 30 days of cost, per day, per service.
   Each Cost Explorer API request costs $0.01, so run this once a day
   and work from the saved JSON while developing.
2. CloudWatch: the EstimatedCharges billing metric (month-to-date total).
   Needs "Receive CloudWatch Billing Alerts" turned on in Billing Preferences.

Both live only in us-east-1.
"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import boto3

REGION = "us-east-1"          # Cost Explorer and billing metrics exist only here
RAW_DIR = Path("data/raw")


def fetch_cost_by_service(days: int = 30) -> dict:
    """Return the raw Cost Explorer response for the last `days` days."""
    end = date.today()                    # End is exclusive, so today's partial data is left out
    start = end - timedelta(days=days)

    ce = boto3.client("ce", region_name=REGION)
    return ce.get_cost_and_usage(
        TimePeriod={"Start": start.isoformat(), "End": end.isoformat()},
        Granularity="DAILY",
        Metrics=["UnblendedCost"],
        GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
    )


def get_estimated_charges(days: int = 30) -> list[dict]:
    """Return daily EstimatedCharges data points (month-to-date USD), oldest first."""
    end = datetime.now(timezone.utc)      # CloudWatch wants datetimes in UTC, not date strings
    start = end - timedelta(days=days)

    cloudwatch = boto3.client("cloudwatch", region_name=REGION)
    response = cloudwatch.get_metric_statistics(
        Namespace="AWS/Billing",
        MetricName="EstimatedCharges",
        Dimensions=[{"Name": "Currency", "Value": "USD"}],  # the total bill, not one service
        StartTime=start,
        EndTime=end,
        Period=86400,                     # one data point per day (seconds)
        Statistics=["Maximum"],           # running total, so the day's max is its latest value
    )

    # CloudWatch does not return data points in time order
    return sorted(response["Datapoints"], key=lambda point: point["Timestamp"])


def save_raw(data, prefix: str) -> Path:
    """Save data to data/raw/<prefix>_<today>.json and return the path."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / f"{prefix}_{date.today().isoformat()}.json"
    with path.open("w") as f:
        # default=str turns datetimes (which json can't serialise) into strings
        json.dump(data, f, indent=2, default=str)
    return path


if __name__ == "__main__":
    # Only runs when you execute the file directly, never on import,
    # so a test or the Lambda can't make a paid call by accident.
    # Comment out the Cost Explorer lines if you already have today's file,
    # so you don't pay for the same data twice.

    # costs = fetch_cost_by_service()
    # print(f"Cost Explorer: {len(costs['ResultsByTime'])} days -> {save_raw(costs, 'cost')}")
    # if costs.get("NextPageToken"):
    #     print("Note: there are more pages (each extra page is another $0.01 request)")

    charges = get_estimated_charges()
    print(f"EstimatedCharges: {len(charges)} data points -> {save_raw(charges, 'charges')}")
    if not charges:
        print("No data points yet: normal if billing alerts were just turned on (published about every 6 hours)")
