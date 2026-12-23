"""Summarise Lambda performance from its platform.report log records (free to read).

Each invocation writes one platform.report record (JSON log format, system log
level INFO) with: duration, billed duration, memory size, max memory used, and
init duration on a cold start only.

    python scripts/metrics/lambda_reports.py                              # cost-pull, last 7 days
    python scripts/metrics/lambda_reports.py --function cloudguard-ai-dev-hard-cap --days 14

Prints numbers only: no request IDs, ARNs or account IDs.
"""

import argparse
import json
import statistics
import time
from datetime import datetime, timedelta

import boto3


def reports(logs, log_group: str, since_ms: int) -> list[dict]:
    found = []
    paginator = logs.get_paginator("filter_log_events")
    for page in paginator.paginate(
        logGroupName=log_group,
        startTime=since_ms,
        filterPattern='{ $.type = "platform.report" }',
    ):
        for event in page["events"]:
            try:
                record = json.loads(event["message"])["record"]
            except (ValueError, KeyError):
                continue
            metrics = record.get("metrics", {})
            found.append({
                "time": record.get("time") or json.loads(event["message"]).get("time"),
                "status": record.get("status"),
                "duration": metrics.get("durationMs"),
                "memory_size": metrics.get("memorySizeMB"),
                "max_memory": metrics.get("maxMemoryUsedMB"),
                "init": metrics.get("initDurationMs"),
            })
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--function", default="cloudguard-ai-dev-cost-pull")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--region", default="ap-south-1")
    args = parser.parse_args()

    logs = boto3.client("logs", region_name=args.region)
    since = int((time.time() - args.days * 86400) * 1000)
    rows = reports(logs, f"/aws/lambda/{args.function}", since)
    if not rows:
        print("No platform.report records yet. They appear for invocations after system_log_level=INFO was deployed.")
        return

    print(f"Function: {args.function}   Invocations: {len(rows)} (last {args.days} days)\n")
    print(f"{'time (UTC)':<26} {'status':<8} {'duration ms':>12} {'init ms':>9} {'max mem MB':>11}")
    for r in rows:
        init = f"{r['init']:.0f}" if r["init"] else "-"
        print(f"{str(r['time'])[:25]:<26} {str(r['status']):<8} {r['duration']:>12.0f} {init:>9} "
              f"{r['max_memory']:>8}/{r['memory_size']}")

    durations = [r["duration"] for r in rows if r["duration"] is not None]
    warm = [r["duration"] for r in rows if r["duration"] is not None and not r["init"]]
    inits = [r["init"] for r in rows if r["init"]]
    mem = [r["max_memory"] for r in rows if r["max_memory"] is not None]
    print()
    print(f"Duration:        median {statistics.median(durations):.0f} ms, max {max(durations):.0f} ms (all runs)")
    if warm:
        print(f"Warm duration:   median {statistics.median(warm):.0f} ms")
    if inits:
        print(f"Cold-start init: median {statistics.median(inits):.0f} ms over {len(inits)} cold starts")
    print(f"Max memory used: {max(mem)} MB of {rows[0]['memory_size']} MB")

    # Scheduled runs: the schedule fires at 09:00 IST = 03:30 UTC; the report is written when the run ends
    finished_after = []
    for r in rows:
        try:
            ended = datetime.fromisoformat(str(r["time"]).replace("Z", "+00:00"))
        except ValueError:
            continue
        scheduled = ended.replace(hour=3, minute=30, second=0, microsecond=0)
        if timedelta(0) <= ended - scheduled <= timedelta(minutes=15):
            finished_after.append((ended - scheduled).total_seconds())
    if finished_after:
        print(f"Scheduled runs:  finished a median {statistics.median(finished_after):.1f} s after the 09:00 IST "
              f"trigger ({len(finished_after)} runs)")


if __name__ == "__main__":
    main()
