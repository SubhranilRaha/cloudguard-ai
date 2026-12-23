"""Analysis step: detect today's spend anomalies and get an LLM verdict for each.

Kept separate from handler.py so it has no S3 or Cost Explorer code and can be
tested with fake data and a fake Bedrock client.
"""

from detection import isolation_forest_anomalies, latest_anomalies, zscore_anomalies
from verdict import explain_anomalies


def combine(*anomaly_lists: list[dict]) -> list[dict]:
    """Merge results from several methods: one entry per (date, service).

    If both methods flag the same service on the same day, keep one entry,
    record both methods ("zscore+isolation_forest") and the larger increase.
    """
    merged: dict[tuple, dict] = {}
    for anomalies in anomaly_lists:
        for anomaly in anomalies:
            key = (anomaly["date"], anomaly["service"])
            if key not in merged:
                merged[key] = dict(anomaly)
                continue
            existing = merged[key]
            if anomaly["method"] not in existing["method"].split("+"):
                existing["method"] += "+" + anomaly["method"]
            existing["increase"] = max(existing["increase"], anomaly["increase"])
            for field in ("z_score", "score"):          # keep each method's own number
                if field in anomaly and field not in existing:
                    existing[field] = anomaly[field]
    return list(merged.values())


def analyse(data: dict, client=None, model_id: str | None = None) -> dict:
    """Run both detectors over the history, keep the latest day, explain each anomaly."""
    if not data["days"]:
        return {"date": None, "anomaly_count": 0, "anomalies": []}

    found = combine(zscore_anomalies(data), isolation_forest_anomalies(data))
    today = latest_anomalies(found, data)               # act only on the newest day
    explained = explain_anomalies(today, client=client, model_id=model_id)

    return {
        "date": data["days"][-1]["date"],
        "anomaly_count": len(explained),
        "anomalies": explained,
    }
