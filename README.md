# CloudGuard AI

**An AWS cost guard with an LLM verdict.** CloudGuard AI pulls your daily AWS spend, flags unusual spikes, asks an LLM to explain each one, and waits for your approval in Slack before it acts. Its hard-cap mode can stop or scale down resources, and it runs in dry-run first.

> 🚧 **Status:** in progress. Target: **14 Dec 2026**.

## Why

Cloud bills can spike without warning, for example from a forgotten resource, a misconfiguration or a compromised machine. AWS Budgets only *alert* you, hours after the spend has happened. CloudGuard AI adds detection, an explanation of what's going on, and a controlled, human-approved way to act.

## Planned architecture

```mermaid
flowchart LR
    EB[EventBridge<br/>daily schedule] --> L[Lambda]
    L --> CE[Cost Explorer<br/>+ CloudWatch]
    L --> AD[Anomaly detection<br/>z-score, Isolation Forest]
    AD --> LLM[LLM verdict<br/>Azure OpenAI + Semantic Kernel]
    LLM --> S[Slack<br/>Approve / Reject]
    S --> HC[Hard-cap action<br/>dry-run first]
```

1. **EventBridge** triggers a **Lambda** function once a day.
2. The Lambda pulls the last 30 days of cost by service from **Cost Explorer**, plus a **CloudWatch** metric, using boto3.
3. **Anomaly detection** flags unusual spend, first with a z-score and then with an Isolation Forest.
4. An **LLM** (Azure OpenAI with Semantic Kernel) explains each anomaly as structured JSON: likely cause, risk and suggested action.
5. A **Slack** message asks for approval (Approve / Reject). The Slack token is stored in AWS Secrets Manager.
6. The **hard-cap mode** stops or scales down resources. It runs in **dry-run** first, so it only logs what it would do, and a CloudWatch alarm watches overall spend.

## Tech stack

| Area | Tools |
|---|---|
| Language | Python, boto3 |
| AWS | Lambda, EventBridge, Cost Explorer, CloudWatch, Secrets Manager, IAM, S3 |
| Detection | z-score, Isolation Forest (scikit-learn) |
| LLM | Azure OpenAI, Semantic Kernel |
| Approval | Slack |
| Infrastructure as code | Terraform (remote state in S3) |
| CI/CD | GitHub Actions: lint, pytest and `terraform plan` on every PR; deploy on merge |

## Safety principles

- Budget alerts on the account before anything is created
- Least-privilege IAM role for each Lambda
- No access keys in code; secrets live in Secrets Manager
- Every resource tagged; unused resources destroyed after each session
- No action without human approval, and dry-run before any real action

## Repository layout

```
src/         Python source (cost pull, detection, LLM verdict, Slack, actions)
terraform/   Infrastructure as code
tests/       pytest tests
```

## Setup

Coming soon.

## License

MIT