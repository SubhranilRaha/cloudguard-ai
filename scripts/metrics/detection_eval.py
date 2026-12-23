"""Measure detection accuracy on synthetic data (free: no AWS calls).

For every trial it builds a 30-day cost history with random noise, then on the last day:
  - spike trials: adds a known dollar amount to ONE random service
  - broad trials: raises EVERY service by the same factor (no single service stands out)
  - normal trials: changes nothing
and checks what z-score and Isolation Forest flag on the last day.

Reported per detector:
  caught       spike trials where the spiked service was flagged
               (broad trials: anything flagged)
  false alarm  normal trials where anything was flagged

Both detectors ignore increases under $0.50 a day by design (the alert floor),
so the spike sizes start at $0.50.

    python scripts/metrics/detection_eval.py                 # 100 trials per multiplier
    python scripts/metrics/detection_eval.py --trials 200 --seed 7
"""

import argparse
import random
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from detection import isolation_forest_anomalies, latest_anomalies, zscore_anomalies  # noqa: E402

# A small dev account: daily cost per service in USD (similar to tests/fake_data.py)
BASELINE = {
    "AWS Lambda": 0.01,
    "Amazon Elastic Compute Cloud - Compute": 1.20,
    "Amazon Relational Database Service": 0.40,
    "Amazon Simple Storage Service": 0.05,
    "AmazonCloudWatch": 0.02,
}
NOISE = 0.08          # +/- 8% random daily variation
DAYS = 30
SPIKES_USD = [0.50, 1.00, 2.00, 5.00]   # added to one service on the last day
BROAD_FACTOR = 1.6                      # every service x1.6 on the last day


def month(rng: random.Random, spike_service: str | None = None, spike_usd: float = 0.0, broad: float = 1.0) -> dict:
    start = date(2026, 11, 1)
    days = []
    for i in range(DAYS):
        by_service = {s: round(v * (1 + rng.uniform(-NOISE, NOISE)), 4) for s, v in BASELINE.items()}
        if i == DAYS - 1:
            by_service = {k: round(v * broad, 4) for k, v in by_service.items()}
            if spike_service:
                by_service[spike_service] = round(by_service[spike_service] + spike_usd, 4)
        days.append({
            "date": (start + timedelta(days=i)).isoformat(),
            "estimated": False,
            "total": round(sum(by_service.values()), 4),
            "by_service": by_service,
        })
    return {"services": sorted(BASELINE), "days": days}


def flagged(detector, data: dict) -> list[dict]:
    return latest_anomalies(detector(data), data)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=100, help="trials per multiplier, and normal trials")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    detectors = {"z-score": zscore_anomalies, "Isolation Forest": isolation_forest_anomalies}

    print(f"Synthetic months: {DAYS} days, {len(BASELINE)} services, noise +/-{NOISE:.0%}, "
          f"{args.trials} trials per row, seed {args.seed}\n")
    print(f"{'last-day change':<26} | " + " | ".join(f"{n:>16}" for n in detectors) + " | either")

    def row(label: str, results: dict, either: int) -> None:
        print(f"{label:<26} | " + " | ".join(f"{results[n]:>9}/{args.trials:<6}" for n in detectors)
              + f" | {either}/{args.trials}")

    for usd in SPIKES_USD:
        caught = {n: 0 for n in detectors}
        either = 0
        for _ in range(args.trials):
            service = rng.choice(list(BASELINE))
            data = month(rng, spike_service=service, spike_usd=usd)
            hits = {n: any(a["service"] == service for a in flagged(d, data)) for n, d in detectors.items()}
            for n in detectors:
                caught[n] += hits[n]
            either += any(hits.values())
        row(f"+${usd:.2f} on one service", caught, either)

    caught = {n: 0 for n in detectors}
    either = 0
    for _ in range(args.trials):
        data = month(rng, broad=BROAD_FACTOR)
        hits = {n: bool(flagged(d, data)) for n, d in detectors.items()}
        for n in detectors:
            caught[n] += hits[n]
        either += any(hits.values())
    row(f"every service x{BROAD_FACTOR}", caught, either)

    false_alarms = {n: 0 for n in detectors}
    either = 0
    for _ in range(args.trials):
        data = month(rng)
        hits = {n: bool(flagged(d, data)) for n, d in detectors.items()}
        for n in detectors:
            false_alarms[n] += hits[n]
        either += any(hits.values())
    print()
    row("normal day (false alarms)", false_alarms, either)


if __name__ == "__main__":
    main()
