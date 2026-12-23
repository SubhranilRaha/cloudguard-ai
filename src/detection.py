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


def isolation_forest_anomalies(
    data: dict,
    min_increase: float = DEFAULT_MIN_INCREASE,
    contamination: float = 0.05,
    random_state: int = 42,
) -> list[dict]:
    """Method 2: Isolation Forest over ALL services at once.

    Each day is one point with one feature per service. The forest builds many
    random trees that split the data; unusual days get isolated in fewer splits.
    This can catch days where several services are a little high together,
    which a per-service z-score can miss.

    scikit-learn is imported here, not at the top of the file, so code that only
    needs the z-score (and the Lambda zip) doesn't have to load it.
    """
    from sklearn.ensemble import IsolationForest

    days = data["days"]
    services = data["services"]
    if len(days) < MIN_HISTORY:
        return []

    # Rows = days, columns = services
    matrix = [[day["by_service"].get(s, 0.0) for s in services] for day in days]

    model = IsolationForest(
        n_estimators=200,
        contamination=contamination,   # expected share of unusual days (about 1 in 20)
        random_state=random_state,     # repeatable results
    )
    labels = model.fit_predict(matrix)       # -1 = outlier, 1 = normal
    scores = model.score_samples(matrix)     # lower = more unusual

    # Typical cost per service: the median is not pulled up by the spike itself
    medians = {s: sorted(row[j] for row in matrix)[len(matrix) // 2] for j, s in enumerate(services)}

    anomalies = []
    for i, day in enumerate(days):
        if labels[i] != -1:
            continue

        # The forest flags unusual days in BOTH directions; a cost guard only cares about higher spend.
        increases = {s: day["by_service"].get(s, 0.0) - medians[s] for s in services}
        total_increase = sum(v for v in increases.values() if v > 0)
        if total_increase < min_increase:
            continue

        top_service = max(increases, key=increases.get)  # the service that moved the most
        anomalies.append({
            "date": day["date"],
            "service": top_service,
            "amount": round(day["by_service"].get(top_service, 0.0), 4),
            "baseline": round(medians[top_service], 4),
            "increase": round(total_increase, 4),
            "score": round(float(scores[i]), 4),
            "estimated": day["estimated"],
            "method": "isolation_forest",
        })

    return anomalies


def latest_anomalies(anomalies: list[dict], data: dict) -> list[dict]:
    """Keep only anomalies on the most recent day: what the daily run should act on."""
    latest = data["days"][-1]["date"]
    return [a for a in anomalies if a["date"] == latest]
