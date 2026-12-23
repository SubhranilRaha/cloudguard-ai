"""Fake daily cost data for testing the anomaly detectors.

Produces the SAME shape as transform.flatten(), so detectors can't tell
fake data from real data:

{
  "services": ["AWS Lambda", ...],
  "days": [
    {"date": "2026-11-09", "estimated": false, "total": 1.71,
     "by_service": {"AWS Lambda": 0.01, ...}},
    ...
  ]
}

Why fake data? A real account with $0 spend has nothing to detect, and a
real spike can't be produced on demand. Fake data is free, repeatable
(same seed -> same numbers) and lets us plant a spike exactly where we want.
"""

import json
import random
from datetime import date, timedelta
from pathlib import Path

# Typical daily cost per service in USD: the "normal" level each day varies around
BASELINE = {
    "AWS Lambda": 0.01,
    "Amazon Elastic Compute Cloud - Compute": 1.20,
    "Amazon Relational Database Service": 0.40,
    "Amazon Simple Storage Service": 0.05,
    "AmazonCloudWatch": 0.02,
}

NOISE = 0.08            # normal day-to-day wobble: about +/-8%
ESTIMATED_DAYS = 3      # like Cost Explorer, the most recent days are "estimated"
DECIMALS = 4


def make_days(
    n_days: int = 30,
    end: date | None = None,
    seed: int = 42,
    spike_day: int | None = None,
    spike_service: str = "Amazon Elastic Compute Cloud - Compute",
    spike_multiplier: float = 8.0,
) -> dict:
    """Build n_days of fake daily costs, optionally with one planted spike.

    spike_day is an index into the days (0 = oldest, -1 = most recent).
    """
    rng = random.Random(seed)            # own generator: repeatable, no global state
    end = end or date.today()            # End is exclusive, like Cost Explorer
    start = end - timedelta(days=n_days)
    spike_index = None if spike_day is None else range(n_days)[spike_day]

    days = []
    for i in range(n_days):
        by_service = {}
        for service, base in BASELINE.items():
            amount = base * rng.gauss(1.0, NOISE)
            if i == spike_index and service == spike_service:
                amount *= spike_multiplier
            by_service[service] = round(max(amount, 0.0), DECIMALS)

        days.append({
            "date": (start + timedelta(days=i)).isoformat(),
            "estimated": i >= n_days - ESTIMATED_DAYS,
            "total": round(sum(by_service.values()), DECIMALS),
            "by_service": by_service,
        })

    return {"services": sorted(BASELINE), "days": days}


if __name__ == "__main__":
    # Writes two files to look at: a normal month and one with a spike on the last day
    out_dir = Path("data/fake")
    out_dir.mkdir(parents=True, exist_ok=True)

    for name, spike in [("normal", None), ("spike", -1)]:
        data = make_days(spike_day=spike)
        path = out_dir / f"daily_costs_{name}.json"
        path.write_text(json.dumps(data, indent=2))
        last = data["days"][-1]
        print(f"{path}: {len(data['days'])} days, last day total ${last['total']:.2f}")
