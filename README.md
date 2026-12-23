# CloudGuard AI

**An AWS cost guard with an LLM verdict.** Every morning it pulls the account's daily
cost data, detects spend anomalies with two methods, asks an LLM to explain each one,
and posts a Slack alert. A person approves or rejects any action, and a hard cap
carries out approved actions, dry-run first.

Built to run the way a production service would: serverless, least-privilege IAM,
reusable Terraform modules, and a CI/CD pipeline with no stored AWS keys.

![CI](https://github.com/SubhranilRaha/cloudguard-ai/actions/workflows/ci.yml/badge.svg)

---

![CloudGuard AI demo: anomaly, Bedrock verdict, Slack approval, dry-run report](docs/images/demo.gif)

## What it does

1. **Pulls cost data** once a day: Cost Explorer (daily cost by service, last 30 days)
   and the CloudWatch `EstimatedCharges` metric, saved as raw and processed JSON in S3.
2. **Detects anomalies** with two detectors and merges their results:
   - **z-score** against a trailing 14-day baseline per service (catches a single service spiking)
   - **Isolation Forest** (scikit-learn) across all services (catches odd days that no single
     z-score flags, such as every service rising together)
3. **Explains each anomaly with an LLM**: one call per anomaly to **Amazon Bedrock (Nova Lite)**
   through the Converse API. The reply must be JSON with a likely cause, a risk level, a next
   step and an action, and is validated with **Pydantic**. If the LLM fails or replies badly,
   the anomaly still gets a safe "investigate" verdict, so an alert is never lost.
4. **Alerts in Slack** with the cost, the baseline, the detectors that agreed and the verdict.
   **Approve / Reject buttons** appear only when the LLM proposed a real action (`stop` or `scale_down`).
5. **Records the decision** in DynamoDB with conditional writes, so it can only be made once.
6. **Hard cap** carries out approved actions: **dry-run by default**, only on resources tagged
   `CloudGuard=allow`, and reports back in Slack.
7. **Alarms** email on monthly spend, Lambda errors and failed scheduled runs.

## Screenshots

| Slack alert with the Bedrock verdict | Approval and dry-run report |
|---|---|
| ![Slack alert](docs/images/slack-alert.png) | ![Approval](docs/images/approval-dry-run.png) |

| Local run (Bedrock vs Ollama) | CI/CD pipeline |
|---|---|
| ![Local run](docs/images/local-run.png) | ![Pipeline](docs/images/pipeline.png) |

## Architecture

```mermaid
flowchart LR
    EB[EventBridge Scheduler<br/>daily 09:00 IST] -->|retries + DLQ| CP[Lambda: cost-pull<br/>container image, arm64]
    CP -->|GetCostAndUsage| CE[Cost Explorer]
    CP -->|EstimatedCharges| CW[CloudWatch]
    CP -->|raw + processed JSON| S3[(S3 data bucket)]
    CP -->|z-score + Isolation Forest| CP
    CP -->|Converse API| BR[Amazon Bedrock<br/>Nova Lite]
    CP -->|pending approval| DDB[(DynamoDB<br/>approvals)]
    CP -->|alert| SL[Slack]
    SL -->|button click| FU[Function URL<br/>HMAC verified]
    FU --> SA[Lambda: slack-actions]
    SA -->|approved / rejected| DDB
    SA -->|async invoke| HC[Lambda: hard-cap<br/>dry-run default]
    HC -->|tagged resources only| EC2[EC2 / Auto Scaling]
    HC -->|report| SL
    SM[Secrets Manager<br/>Slack token] -.-> CP & SA & HC
    ALM[CloudWatch alarms] -->|SNS email| ME[Me]
```

## Safety design

Safety was the first requirement, because an automated tool that can stop resources is
itself a risk.

- **A person approves every action** in Slack, with a confirmation dialog.
- **The hard cap re-checks the approval** in DynamoDB instead of trusting whoever called it.
- **Opt-in only:** it only considers resources tagged `CloudGuard=allow`, and its IAM role
  can only stop or scale resources with that tag (`aws:ResourceTag` condition).
- **Dry-run by default.** For EC2 it calls `StopInstances` with `DryRun=True`, which proves
  the real call would be allowed without changing anything. It stops; it never terminates or deletes.
- **The public endpoint is minimal.** The Slack click endpoint verifies Slack's HMAC-SHA256
  signature with a 5-minute replay window and a constant-time compare, checks an approver
  allow-list, and its role can only read one secret and start the hard cap.
- **One role per function**, each with only the actions it uses.
- **Secrets** live in Secrets Manager; Terraform creates the secret but never its value
  (a value in Terraform would sit in plain text in the state file).
- **No AWS keys in CI:** GitHub Actions uses OIDC with short-lived credentials.

## Tech stack

| Area | Tools |
|---|---|
| Language | Python 3.12, boto3, scikit-learn, Pydantic |
| Compute | AWS Lambda (container images on ECR, arm64 / Graviton), EventBridge Scheduler |
| Data | S3, DynamoDB (conditional writes, TTL, point-in-time recovery) |
| LLM | Amazon Bedrock (Nova Lite, Converse API, APAC cross-region inference profile); Ollama for local development |
| Integrations | Slack (Block Kit, interactivity), Lambda Function URL |
| Security | IAM least privilege, tag-based access control, Secrets Manager, GitHub OIDC |
| Monitoring | CloudWatch alarms, SNS email, structured JSON logs |
| Infrastructure as code | Terraform (reusable modules, S3 remote state with native locking) |
| CI/CD | GitHub Actions: ruff, pytest, terraform fmt/validate, tflint, checkov, OIDC plan on PRs, approved deploy on merge |

## Repository layout

```
src/                    Lambda code
  handler.py            daily run: pull, detect, explain, alert
  cost_pull.py          Cost Explorer + CloudWatch
  transform.py          raw -> daily cost by service
  detection.py          z-score and Isolation Forest
  pipeline.py           detection + LLM verdict, no AWS I/O
  verdict.py            prompt, Pydantic schema, fallback
  llm_clients.py        Bedrock / Ollama behind one interface
  slack_notify.py       Block Kit alert
  slack_actions.py      button clicks (Function URL)
  approvals.py          DynamoDB approval state
  hard_cap.py           approved actions, dry-run first
tests/                  pytest, every AWS and Slack call faked
scripts/
  run_local.py          run the analysis on your machine (no AWS calls)
  build_and_push.sh     build the arm64 image, tag with the commit, push to ECR
terraform/
  bootstrap/            state bucket (local state)
  ci/                   GitHub OIDC provider and CI roles (applied by hand)
  environments/dev/     the stack
  modules/              iam_lambda_role, lambda_function, eventbridge_schedule,
                        ecr_repository, sns_alerts
slack/manifest.yaml     Slack app configuration
.github/workflows/      CI/CD
```

## Run it locally

No AWS calls: it reads a cost file from disk and uses a local model.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q

ollama pull llama3.2:3b
python tests/fake_data.py                                    # writes data/fake/*.json
python scripts/run_local.py data/fake/daily_costs_spike.json

# with Bedrock instead (needs AWS credentials and model access)
LLM_PROVIDER=bedrock python scripts/run_local.py data/fake/daily_costs_spike.json
```

## Deploy your own

Prerequisites: an AWS account with billing alerts on, Terraform 1.10+, Docker, a Slack workspace.

1. **State bucket:** change the bucket names in the variables first (S3 names are global), then
   `terraform -chdir=terraform/bootstrap init && terraform -chdir=terraform/bootstrap apply`.
2. **Slack app:** create it from `slack/manifest.yaml`, install it, invite the bot to a channel.
3. **Variables:** put `alert_email = "..."` in `terraform/environments/dev/terraform.tfvars` (git-ignored).
4. **ECR repository first** (the Lambdas need an image to exist):
   `terraform -chdir=terraform/environments/dev init`, then
   `terraform -chdir=terraform/environments/dev apply -target=module.ecr -var image_tag=none`.
5. **Image:** `scripts/build_and_push.sh` builds for arm64, pushes, and prints the tag.
6. **Stack:** `terraform -chdir=terraform/environments/dev apply -var image_tag=<tag>`.
7. **Slack secret value** (never in Terraform): pipe
   `{"bot_token": "...", "channel_id": "...", "signing_secret": "..."}` into
   `aws secretsmanager put-secret-value --secret-id cloudguard-ai/dev/slack --secret-string file:///dev/stdin`.
8. **Interactivity:** set the Slack app's Request URL to `terraform output -raw slack_actions_url`.
9. **Test:** invoke `cloudguard-ai-dev-cost-pull` with `{"action": "slack_test", "with_buttons": true}`,
   approve the TEST alert and look for the dry-run report.
10. **CI/CD (optional):** apply `terraform/ci`, add the role ARNs and `ALERT_EMAIL` as GitHub secrets,
    and create a `production` environment with a required reviewer.

## CI/CD

| Event | What runs |
|---|---|
| Pull request | ruff + pytest; terraform fmt, validate, tflint, checkov; `terraform plan` with a read-only OIDC role (summary only, since logs are public) |
| Merge to main | the same checks, then **deploy** after approval on the `production` environment: build the arm64 image, push to ECR, plan, apply that plan, smoke test |

## Cost

Designed to stay in the free tier or within a few cents a month:
Cost Explorer is called once a day ($0.01 per call), one Secrets Manager secret ($0.40/month),
ECR keeps only the last 3 images, DynamoDB is on-demand, 6 CloudWatch alarms are inside the
free 10, and Bedrock is called only for anomalies (at most 5 calls a run, a fraction of a cent each).

## Decisions and trade-offs

- **Two detectors:** z-score is simple and explainable per service; Isolation Forest catches
  multi-service patterns. An anomaly found by both is one alert and one LLM call.
- **Container image instead of a zip:** scikit-learn and pydantic-core are compiled and too
  large for a Lambda zip; the image is built for arm64 and tagged with the git commit (immutable tags).
- **Pluggable LLM backend:** when my account's Bedrock quota was on hold, I kept building
  against Ollama. Switching back was one environment variable.
- **AWS-managed encryption instead of customer-managed KMS keys:** everything is encrypted at
  rest; a customer key costs about $1/month each and adds key-policy control this project doesn't need.
- **Separate CI stack:** the pipeline can't change its own permissions.

## What I'd improve next

- Turn checkov from report-only to blocking once each finding is fixed or skipped with a reason.
- A permissions boundary for the deploy role instead of PowerUserAccess.
- Cap the LLM's risk level in code by dollar amount, and evaluate verdicts on a labelled set of anomalies.
- Separate dev and prod accounts, promoting the same image.

## License

MIT