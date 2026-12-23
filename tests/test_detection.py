"""Tests for the anomaly detectors, using fake data (no AWS calls, no cost)."""

import pytest

from detection import isolation_forest_anomalies, latest_anomalies, zscore_anomalies
from fake_data import make_days

EC2 = "Amazon Elastic Compute Cloud - Compute"


# ---------------------------------------------------------------------------
# Fixtures: the data each test starts from
# ---------------------------------------------------------------------------

@pytest.fixture
def normal_month():
    """30 ordinary days: costs wobble by about 8%, nothing unusual."""
    return make_days()


@pytest.fixture
def spike_month():
    """Same month, but EC2 costs 8x its normal amount on the last day."""
    return make_days(spike_day=-1)


# ---------------------------------------------------------------------------
# z-score
# ---------------------------------------------------------------------------

def test_zscore_normal_month_has_no_anomalies(normal_month):
    assert zscore_anomalies(normal_month) == []


def test_zscore_flags_the_spike(spike_month):
    anomalies = zscore_anomalies(spike_month)

    assert len(anomalies) == 1
    spike = anomalies[0]
    assert spike["service"] == EC2
    assert spike["date"] == spike_month["days"][-1]["date"]
    assert spike["z_score"] > 3
    assert spike["estimated"] is True   # the last days are marked estimated


def test_zscore_ignores_increases_below_min_dollars(normal_month):
    # A big jump in relative terms, but only a few cents: not worth an alert
    normal_month["days"][-1]["by_service"]["AWS Lambda"] = 0.05   # normally about $0.01
    assert zscore_anomalies(normal_month) == []


def test_zscore_catches_jump_after_flat_zero_history(normal_month):
    # A service that has always cost $0 suddenly costs $5 (standard deviation is 0)
    normal_month["services"].append("Amazon SageMaker")
    for day in normal_month["days"]:
        day["by_service"]["Amazon SageMaker"] = 0.0
    normal_month["days"][-1]["by_service"]["Amazon SageMaker"] = 5.0

    anomalies = zscore_anomalies(normal_month)
    assert [a["service"] for a in anomalies] == ["Amazon SageMaker"]
    assert anomalies[0]["z_score"] is None   # infinite z, stored as None


def test_zscore_ignores_cost_drops(normal_month):
    normal_month["days"][-1]["by_service"][EC2] = 0.0   # EC2 stopped: cheaper, not a risk
    assert zscore_anomalies(normal_month) == []


# ---------------------------------------------------------------------------
# Isolation Forest
# ---------------------------------------------------------------------------

def test_isolation_forest_normal_month_has_no_anomalies(normal_month):
    assert isolation_forest_anomalies(normal_month) == []


def test_isolation_forest_flags_the_spike(spike_month):
    anomalies = isolation_forest_anomalies(spike_month)

    assert len(anomalies) == 1
    assert anomalies[0]["service"] == EC2
    assert anomalies[0]["date"] == spike_month["days"][-1]["date"]


def test_isolation_forest_catches_what_zscore_misses(normal_month):
    # Every service 60% higher on the same day: each one alone looks fine
    last = normal_month["days"][-1]
    for service in last["by_service"]:
        last["by_service"][service] *= 1.6

    assert latest_anomalies(zscore_anomalies(normal_month), normal_month) == []
    flagged = isolation_forest_anomalies(normal_month)
    assert [a["date"] for a in flagged] == [last["date"]]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def test_latest_anomalies_keeps_only_the_last_day():
    data = make_days(spike_day=20)   # spike in the middle of the month
    anomalies = zscore_anomalies(data)

    assert len(anomalies) == 1                    # the mid-month spike is found...
    assert latest_anomalies(anomalies, data) == []  # ...but it isn't today's problem
