"""Spend anomaly detection for CloudGuard AI.

Input: the daily-by-service table from transform.flatten() (or tests/fake_data.py).
Output: a list of anomaly dicts, one per (day, service) that looks unusual.

Method 1: z-score against a trailing window
  For each service and day, compare the day's cost with the previous `window` days:
      z = (today - mean) / standard deviation
  A large z means "far outside what this service normally costs".
  Only past days are used, so a spike can't hide itself by raising its own average.

Pure Python (statistics module): no NumPy needed, so the Lambda zip stays small.
"""

from statistics import mean, pstdev

DEFAULT_WINDOW = 14         # compare with the previous two weeks
DEFAULT_THRESHOLD = 3.0     # flag days more than 3 standard deviations above normal
DEFAULT_MIN_INCREASE = 0.50 # ignore jumps smaller than $0.50: not worth an alert
MIN_HISTORY = 7             # need at least a week of history before judging a day


def zscore_anomalies(
    data: dict,
    window: int = DEFAULT_WINDOW,
    threshold: float = DEFAULT_THRESHOLD,
    min_increase: float = DEFAULT_MIN_INCREASE,
) -> list[dict]:
    """Return every (day, service) whose cost is unusually HIGH for that service."""
    days = data["days"]
    anomalies = []

    for i in range(MIN_HISTORY, len(days)):
        history = days[max(0, i - window):i]          # past days only
        today = days[i]

        for service in data["services"]:
            amount = today["by_service"].get(service, 0.0)
            past = [day["by_service"].get(service, 0.0) for day in history]
            baseline = mean(past)
            spread = pstdev(past)
            increase = amount - baseline

            if increase < min_increase:
                continue                              # too small (or a drop): not a cost risk

            if spread == 0:
                z = float("inf")                      # flat history, then a jump: clearly unusual
            else:
                z = increase / spread

            if z >= threshold:
                anomalies.append({
                    "date": today["date"],
                    "service": service,
                    "amount": round(amount, 4),
                    "baseline": round(baseline, 4),
                    "increase": round(increase, 4),
                    "z_score": None if z == float("inf") else round(z, 2),
                    "estimated": today["estimated"],  # recent days may still change
                    "method": "zscore",
                })

    return anomalies


def latest_anomalies(anomalies: list[dict], data: dict) -> list[dict]:
    """Keep only anomalies on the most recent day: what the daily run should act on."""
    latest = data["days"][-1]["date"]
    return [a for a in anomalies if a["date"] == latest]