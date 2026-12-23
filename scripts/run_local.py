"""Run the CloudGuard AI analysis on your Mac with a local LLM (Ollama).

No AWS calls at all: it reads a cost file that is already on disk, runs both
detectors and asks Ollama to explain each anomaly on the latest day.

    python scripts/run_local.py                                    # newest data/processed file
    python scripts/run_local.py data/fake/daily_costs_spike.json   # demo spike
    python scripts/run_local.py data/fake/daily_costs_spike.json --json
    python scripts/run_local.py data/fake/daily_costs_spike.json --slack   # also post to Slack

Needs Ollama running (the Ollama app, or `ollama serve`) with the model pulled.
LLM_PROVIDER defaults to ollama here; set OLLAMA_MODEL to try another model.
--slack needs SLACK_BOT_TOKEN and SLACK_CHANNEL_ID in the environment (never in a file in git).
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("LLM_PROVIDER", "ollama")

from pipeline import analyse  # noqa: E402  (needs the path set above)
from slack_notify import notify_anomalies  # noqa: E402


def newest_processed_file() -> Path:
    files = sorted((ROOT / "data" / "processed").glob("daily_costs_*.json"))
    if not files:
        sys.exit("No data/processed/daily_costs_*.json found. Pass a file, e.g. data/fake/daily_costs_spike.json")
    return files[-1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Local CloudGuard AI run with Ollama")
    parser.add_argument("file", nargs="?", help="daily_costs JSON (flatten shape)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    parser.add_argument("--slack", action="store_true", help="also post each anomaly to Slack")
    args = parser.parse_args()

    path = Path(args.file) if args.file else newest_processed_file()
    data = json.loads(path.read_text())

    print(f"Provider: {os.environ['LLM_PROVIDER']}   File: {path.name}   Days: {len(data['days'])}")
    result = analyse(data)

    if args.slack:
        token = os.environ.get("SLACK_BOT_TOKEN")
        channel = os.environ.get("SLACK_CHANNEL_ID")
        if not token or not channel:
            sys.exit("Set SLACK_BOT_TOKEN and SLACK_CHANNEL_ID first (export them in this terminal).")
        sent = notify_anomalies(result, token, channel)
        print(f"Posted {len(sent)} Slack message(s).")

    if args.json:
        print(json.dumps(result, indent=2))
        return

    if not result["anomalies"]:
        print(f"No spend anomalies on {result['date']}. No LLM calls made.")
        return

    for a in result["anomalies"]:
        v = a["verdict"]
        print()
        print(f"ANOMALY  {a['date']}  {a['service']}")
        print(f"  Cost      ${a['amount']:.2f} vs usual ${a['baseline']:.2f}  (+${a['increase']:.2f}, {a['method']})")
        print(f"  Risk      {v['risk']}      Action: {v['action']}      LLM ok: {v['llm_ok']}")
        print(f"  Cause     {v['likely_cause']}")
        print(f"  Next step {v['suggested_action']}")


if __name__ == "__main__":
    main()
