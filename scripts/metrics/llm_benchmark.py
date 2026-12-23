"""Measure the LLM verdict on Bedrock: latency, tokens and cost per verdict.

COSTS MONEY (very little): each verdict is one Bedrock call of a few hundred tokens.
10 verdicts on Nova Lite is far below one US cent. Prices are NOT hard-coded:
pass them from the Bedrock pricing page (Amazon Nova, the price for your region).

    python scripts/metrics/llm_benchmark.py --n 10 \\
        --input-price-per-1m <USD> --output-price-per-1m <USD>

Uses the same code path as the Lambda (verdict.get_verdict), so the numbers
include prompt building, the Converse call and Pydantic validation.
Prints no account IDs or ARNs.
"""

import argparse
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from verdict import Verdict, get_verdict  # noqa: E402

SAMPLES = [
    {"date": "2026-12-10", "service": "Amazon Elastic Compute Cloud - Compute", "amount": 8.39,
     "baseline": 1.25, "increase": 7.14, "method": "zscore+isolation_forest", "estimated": True},
    {"date": "2026-12-10", "service": "Amazon Simple Storage Service", "amount": 2.04,
     "baseline": 0.05, "increase": 1.99, "method": "zscore+isolation_forest", "estimated": True},
    {"date": "2026-12-10", "service": "AmazonCloudWatch", "amount": 1.10,
     "baseline": 0.02, "increase": 1.08, "method": "zscore", "estimated": False},
    {"date": "2026-12-10", "service": "Amazon Relational Database Service", "amount": 3.20,
     "baseline": 0.40, "increase": 2.80, "method": "isolation_forest", "estimated": False},
]


class TimedClient:
    """Wraps bedrock-runtime and records each call's wall time, Bedrock latency and tokens."""

    def __init__(self, client):
        self.client = client
        self.calls = []

    def converse(self, **kwargs):
        t0 = time.perf_counter()
        response = self.client.converse(**kwargs)
        self.calls.append({
            "wall_ms": (time.perf_counter() - t0) * 1000,
            "bedrock_ms": response.get("metrics", {}).get("latencyMs"),
            "in": response.get("usage", {}).get("inputTokens", 0),
            "out": response.get("usage", {}).get("outputTokens", 0),
        })
        return response


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=10, help="number of verdicts (each is one paid Bedrock call)")
    parser.add_argument("--input-price-per-1m", type=float, required=True, help="USD per 1M input tokens")
    parser.add_argument("--output-price-per-1m", type=float, required=True, help="USD per 1M output tokens")
    args = parser.parse_args()
    if args.n > 50:
        sys.exit("Refusing more than 50 calls: this is a measurement, not a load test.")

    import boto3

    model_id = os.environ.get("BEDROCK_MODEL_ID", "apac.amazon.nova-lite-v1:0")
    region = os.environ.get("BEDROCK_REGION", "ap-south-1")
    client = TimedClient(boto3.client("bedrock-runtime", region_name=region))

    valid = 0
    for i in range(args.n):
        verdict = get_verdict(SAMPLES[i % len(SAMPLES)], client, model_id)
        valid += bool(verdict.get("llm_ok"))

    calls = client.calls
    if not calls:
        sys.exit("No Bedrock calls succeeded (check access and quota).")
    wall = [c["wall_ms"] for c in calls]
    tokens_in = [c["in"] for c in calls]
    tokens_out = [c["out"] for c in calls]
    cost = [(c["in"] * args.input_price_per_1m + c["out"] * args.output_price_per_1m) / 1_000_000 for c in calls]

    print(f"Model: {model_id}  Region: {region}  Verdicts: {len(calls)}  Date: {time.strftime('%Y-%m-%d')}")
    print(f"Valid JSON verdicts (Pydantic passed): {valid}/{args.n}")
    print(f"Latency per verdict (wall clock): median {statistics.median(wall):.0f} ms, "
          f"max {max(wall):.0f} ms")
    bedrock = [c["bedrock_ms"] for c in calls if c["bedrock_ms"] is not None]
    if bedrock:
        print(f"Latency reported by Bedrock:      median {statistics.median(bedrock):.0f} ms")
    print(f"Tokens per verdict: {statistics.mean(tokens_in):.0f} in + {statistics.mean(tokens_out):.0f} out (average)")
    print(f"Cost per verdict: ${statistics.mean(cost):.6f}  (whole run: ${sum(cost):.6f})")
    print(f"Fields checked: {', '.join(Verdict.model_fields)}")


if __name__ == "__main__":
    main()
