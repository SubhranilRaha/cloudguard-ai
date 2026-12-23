# CloudGuard AI: measured numbers

Every number here was measured, not estimated. Each row says when and how, so it
can be re-measured. Values marked TBD haven't been measured yet.

Environment: dev stack in ap-south-1, Lambda arm64 container image, Amazon Bedrock
Nova Lite through the APAC cross-region inference profile.

## Tests and CI

| Metric | Value | Date | Method |
|---|---|---|---|
| Automated tests | 81 (all passing) | 2026-12-23 | `pytest -q` (last line) |
| Line coverage of `src/` | 86% (502 of 585 statements) | 2026-12-23 | `pytest --cov=src --cov-report=term -q` (TOTAL row), Python 3.14 locally |
| PR check duration (median of last runs) | 2.0 min (2 green PR runs) | 2026-12-23 | `gh run list --workflow ci.yml --event pull_request` (startedAt to updatedAt) |
| Checkov results | 296 passed, 45 failed, 0 skipped (report-only in CI) | 2026-12-23 | `docker run bridgecrew/checkov -d terraform --framework terraform --compact --quiet` |

Coverage by file: `pipeline.py` 100%, `detection.py` 98%, `verdict.py` 96%,
`slack_notify.py` 95%, `slack_actions.py` 92%, `handler.py` 91%, `hard_cap.py` 91%,
`approvals.py` 90%, `llm_clients.py` 90%, `app_secrets.py` 85%, `cost_pull.py` 36%,
`transform.py` 26%.

## Lambda (cost-pull)

| Metric | Value | Date | Method |
|---|---|---|---|
| Duration, full daily run (median) | TBD | TBD | `scripts/metrics/lambda_reports.py` (platform.report log records) |
| Cold-start init duration (median) | TBD | TBD | same, `initDurationMs` on cold starts |
| Max memory used | TBD of 512 MB | TBD | same, `maxMemoryUsedMB` |
| Scheduled run finished after the 09:00 IST trigger | TBD | TBD | same, report time minus 03:30 UTC |
| Container image size (compressed, in ECR) | 259.5 MB (272,120,310 bytes, tag 2906db5) | 2026-12-23 | `aws ecr describe-images` (`imageSizeInBytes`, latest image) |

## Detection (synthetic data, no AWS)

30-day histories, 5 services, ±8% daily noise; the change is applied on the last day.
Spikes add a dollar amount to one random service; "caught" means that exact service
was flagged. Both detectors ignore increases under $0.50 a day by design (the alert
floor). Method: `python scripts/metrics/detection_eval.py --trials 100 --seed 42`.

| Last-day change | z-score | Isolation Forest | Either |
|---|---|---|---|
| +$0.50 on one service | 50/100 | 74/100 | 75/100 |
| +$1.00 on one service | 100/100 | 100/100 | 100/100 |
| +$2.00 on one service | 100/100 | 100/100 | 100/100 |
| +$5.00 on one service | 100/100 | 100/100 | 100/100 |
| Every service ×1.6 | 100/100 | 100/100 | 100/100 |
| Normal day (false alarms) | 0/100 | 0/100 | 0/100 |

Date measured: 2026-12-23

Summary: all 400 synthetic anomalies of $1/day or more were caught by both detectors,
with 0 false alarms in 100 normal days. At the $0.50 floor the detectors disagree
(z-score 50%, Isolation Forest 74%), because noise moves a spike just above or below
the threshold.

## LLM verdict (Bedrock Nova Lite)

| Metric | Value | Date | Method |
|---|---|---|---|
| Valid JSON verdicts | 10/10 | 2026-12-23 | `scripts/metrics/llm_benchmark.py --n 10` (Pydantic passed) |
| Latency per verdict (median, wall clock) | 731 ms (max 886 ms; Bedrock-reported median 677 ms) | 2026-12-23 | same |
| Tokens per verdict (average) | 397 in + 86 out | 2026-12-23 | same, Converse `usage` |
| Cost per verdict | $0.000053 (about $0.05 per 1,000 verdicts) | 2026-12-23 | same, at Nova Lite Geo cross-region / in-region, Asia Pacific (Mumbai), Standard tier: $0.071 in / $0.284 out per 1M tokens (Bedrock pricing page, checked 2026-12-23) |
| Local end to end: cost file → anomaly → Bedrock verdict → Slack alert | 3.2 s (synthetic spike, local run) | 2026-12-23 | `time` on `LLM_PROVIDER=bedrock python scripts/run_local.py data/fake/daily_costs_spike.json --slack` |

## Cost of running the project

| Metric | Value | Date | Method |
|---|---|---|---|
| Tagged resources, December 2026 (`Project = cloudguard-ai`) | TBD | TBD | Billing console → Cost Explorer, filter Tag Project, group by Service (console, not API). Cost allocation tag activated 2026-12-23, so earlier days aren't counted |
| Whole account, December 2026 (upper bound) | TBD | TBD | Billing console → Bills |

Notes: some costs can't carry the project tag (Cost Explorer API calls, Bedrock
on-demand tokens), so the whole-account figure is the honest upper bound.

| Duration, full daily run, first run in a new container | 27.9 s (1 run) | 2026-12-23 | `scripts/metrics/lambda_reports.py` (platform.report); includes the first import of scikit-learn from the container image |
| Duration, full daily run, warm container | 2.5 s (1 run) | 2026-12-23 | same |
| Cold-start init duration | 1.5 s (1,548 ms, 1 cold start) | 2026-12-23 | same, `initDurationMs` |
| Max memory used | 271 MB of 512 MB | 2026-12-23 | same, `maxMemoryUsedMB` |
| Scheduled run finished after the 09:00 IST trigger | TBD | TBD | same, report time minus 03:30 UTC (from 24 Dec onwards) |