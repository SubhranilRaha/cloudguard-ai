"""Turn the raw Cost Explorer response into a clean daily-by-service table.

Input:  data/raw/cost_<date>.json      (raw response from cost_pull.py)
Output: data/processed/daily_costs_<date>.json

Output shape:
{
  "services": ["AWS Glue", "AmazonCloudWatch", ...],
  "days": [
    {"date": "2026-11-05", "estimated": false, "total": 0.0,
     "by_service": {"AWS Glue": 0.0, "AmazonCloudWatch": 0.0, ...}},
    ...
  ]
}

No AWS calls here, so it's free to run as often as you like.
"""

import json
from pathlib import Path

RAW_DIR = Path("data/raw")
PROCESSED_DIR = Path("data/processed")
DECIMALS = 4      # round away AWS rounding noise like -0.0000000226


def to_amount(value: str) -> float:
    """Convert Cost Explorer's string amount to a rounded float (no -0.0)."""
    return round(float(value), DECIMALS) + 0.0   # + 0.0 turns -0.0 into 0.0


def latest_raw_file() -> Path:
    """Return the newest data/raw/cost_*.json file."""
    files = sorted(RAW_DIR.glob("cost_*.json"))  # names sort by date (YYYY-MM-DD)
    if not files:
        raise FileNotFoundError("No data/raw/cost_*.json yet: run cost_pull.py first")
    return files[-1]


def flatten(raw: dict) -> dict:
    """Flatten the raw response into one row per day, with every service filled in."""
    # 1. Collect every service that appears on any day
    services = sorted({
        group["Keys"][0]
        for day in raw["ResultsByTime"]
        for group in day["Groups"]
    })

    # 2. Build one row per day; a service missing that day means $0
    days = []
    for day in raw["ResultsByTime"]:
        by_service = {service: 0.0 for service in services}
        for group in day["Groups"]:
            service = group["Keys"][0]
            by_service[service] = to_amount(group["Metrics"]["UnblendedCost"]["Amount"])

        days.append({
            "date": day["TimePeriod"]["Start"],
            "estimated": day.get("Estimated", False),   # recent days can still change
            "total": round(sum(by_service.values()), DECIMALS) + 0.0,
            "by_service": by_service,
        })

    return {"services": services, "days": days}


def save_processed(data: dict, source: Path) -> Path:
    """Save next to the raw file's date: data/processed/daily_costs_<date>.json."""
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    run_date = source.stem.removeprefix("cost_")   # "cost_2026-12-05" -> "2026-12-05"
    path = PROCESSED_DIR / f"daily_costs_{run_date}.json"
    with path.open("w") as f:
        json.dump(data, f, indent=2)
    return path


if __name__ == "__main__":
    source = latest_raw_file()
    with source.open() as f:
        raw = json.load(f)

    clean = flatten(raw)
    saved_to = save_processed(clean, source)

    print(f"Read {source}")
    print(f"{len(clean['days'])} days x {len(clean['services'])} services -> {saved_to}")
    print(f"Estimated (may still change): {sum(d['estimated'] for d in clean['days'])} days")
