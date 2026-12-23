"""Tests for src/pipeline.py: detection + LLM verdict together, with a fake Bedrock."""

import json
import random
from datetime import date, timedelta

from pipeline import analyse, combine
from test_verdict import GOOD_REPLY, FakeBedrock, throttling_error

EC2 = "Amazon Elastic Compute Cloud - Compute"
BASELINE = {"AWS Lambda": 0.01, EC2: 1.20, "Amazon S3": 0.05}


def month(spike_index: int | None = None, n_days: int = 30) -> dict:
    """A month in the flatten() shape, with an optional EC2 spike (x8) on one day."""
    rng = random.Random(7)
    start = date(2026, 11, 10)
    days = []
    for i in range(n_days):
        by_service = {s: round(v * (1 + rng.uniform(-0.08, 0.08)), 4) for s, v in BASELINE.items()}
        if i == spike_index:
            by_service[EC2] = round(by_service[EC2] * 8, 4)
        days.append({
            "date": (start + timedelta(days=i)).isoformat(),
            "estimated": i >= n_days - 3,
            "total": round(sum(by_service.values()), 4),
            "by_service": by_service,
        })
    return {"services": sorted(BASELINE), "days": days}


def test_normal_month_makes_no_bedrock_calls():
    fake = FakeBedrock(json.dumps(GOOD_REPLY))
    result = analyse(month(), client=fake, model_id="test")
    assert result["anomaly_count"] == 0
    assert fake.calls == []


def test_spike_today_is_detected_and_explained():
    fake = FakeBedrock(json.dumps(GOOD_REPLY))
    data = month(spike_index=29)
    result = analyse(data, client=fake, model_id="test")

    assert result["date"] == data["days"][-1]["date"]
    assert result["anomaly_count"] == 1
    anomaly = result["anomalies"][0]
    assert anomaly["service"] == EC2
    assert "zscore" in anomaly["method"]
    assert anomaly["verdict"]["llm_ok"] is True
    assert len(fake.calls) == 1                 # one call for one anomaly


def test_old_spike_is_not_acted_on_today():
    fake = FakeBedrock(json.dumps(GOOD_REPLY))
    result = analyse(month(spike_index=20), client=fake, model_id="test")
    assert result["anomaly_count"] == 0
    assert fake.calls == []


def test_bedrock_failure_still_reports_the_anomaly():
    fake = FakeBedrock(error=throttling_error())
    result = analyse(month(spike_index=29), client=fake, model_id="test")
    assert result["anomaly_count"] == 1
    assert result["anomalies"][0]["verdict"]["llm_ok"] is False


def test_combine_merges_same_day_and_service():
    z = [{"date": "d", "service": EC2, "increase": 7.0, "z_score": 80.0, "method": "zscore"}]
    iso = [{"date": "d", "service": EC2, "increase": 7.2, "score": -0.7, "method": "isolation_forest"}]
    merged = combine(z, iso)
    assert len(merged) == 1
    assert merged[0]["method"] == "zscore+isolation_forest"
    assert merged[0]["increase"] == 7.2
    assert merged[0]["z_score"] == 80.0 and merged[0]["score"] == -0.7


def test_empty_data():
    assert analyse({"services": [], "days": []}, client=FakeBedrock())["anomaly_count"] == 0
