# CloudGuard AI: measured numbers

Every number here was measured, not estimated. Each row says when and how, so it
can be re-measured. Values marked TBD haven't been measured yet.

Environment: dev stack in ap-south-1, Lambda arm64 container image, Amazon Bedrock
Nova Lite through the APAC cross-region inference profile.

## Tests and CI

| Metric | Value | Date | Method |
|---|---|---|---|
| Automated tests | TBD | TBD | `pytest -q` (last line) |
| Line coverage of `src/` | TBD | TBD | `pytest --cov=src --cov-report=term -q` (TOTAL row) |
| PR check duration (median of last runs) | TBD | TBD | `gh run list --workflow ci.yml --event pull_request` (startedAt to updatedAt) |
| Checkov results | TBD passed, TBD failed, TBD skipped | TBD | `docker run bridgecrew/checkov -d terraform --framework terraform --compact` |

## Lambda (cost-pull)

| Metric | Value | Date | Method |
|---|---|---|---|
| Duration, full daily run (median) | TBD | TBD | `scripts/metrics/lambda_reports.py` (platform.report log records) |
| Cold-start init duration (median) | TBD | TBD | same, `initDurationMs` on cold starts |
| Max memory used | TBD of 512 MB | TBD | same, `maxMemoryUsedMB` |
| Scheduled run finished after the 09:00 IST trigger | TBD | TBD | same, report time minus 03:30 UTC |
| Container image size (compressed, in ECR) | TBD | TBD | `aws ecr describe-images` (`imageSizeInBytes`, latest image) |

## Detection (synthetic data, no AWS)

30-day histories, 5 services, ±8% daily noise; spike added to one random service on
the last day. Method: `python scripts/metrics/detection_eval.py --trials 100 --seed 42`.

| Last-day change | z-score | Isolation Forest | Either |
|---|---|---|---|
| +$0.50 on one service | TBD | TBD | TBD |
| +$1.00 on one service | TBD | TBD | TBD |
| +$2.00 on one service | TBD | TBD | TBD |
| +$5.00 on one service | TBD | TBD | TBD |
| Every service ×1.6 | TBD | TBD | TBD |
| Normal day (false alarms) | TBD | TBD | TBD |

Date measured: TBD

## LLM verdict (Bedrock Nova Lite)

| Metric | Value | Date | Method |
|---|---|---|---|
| Valid JSON verdicts | TBD | TBD | `scripts/metrics/llm_benchmark.py --n 10` (Pydantic passed) |
| Latency per verdict (median, wall clock) | TBD | TBD | same |
| Tokens per verdict (average) | TBD in + TBD out | TBD | same, Converse `usage` |
| Cost per verdict | TBD | TBD | same, tokens × Bedrock on-demand price for Nova Lite (price used: TBD in / TBD out per 1M tokens) |
| Local end to end: cost file → anomaly → Bedrock verdict → Slack alert | TBD | TBD | `time` on `run_local.py ... --slack` with `LLM_PROVIDER=bedrock` (synthetic spike) |

## Cost of running the project

| Metric | Value | Date | Method |
|---|---|---|---|
| Tagged resources, month to date (`Project = cloudguard-ai`) | TBD | TBD | Billing console → Cost Explorer, filter Tag Project, group by Service (console, not API) |
| Whole account, month to date (upper bound) | TBD | TBD | Billing console → Bills |

Notes: some costs can't carry the project tag (Cost Explorer API calls, Bedrock
on-demand tokens), so the whole-account figure is the honest upper bound.
