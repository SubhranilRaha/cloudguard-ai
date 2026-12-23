# dev environment: wires the reusable modules together.

data "aws_caller_identity" "current" {}

locals {
  name_prefix   = "${var.project}-${var.environment}" # e.g. cloudguard-ai-dev
  function_name = "${local.name_prefix}-cost-pull"

  # Bedrock: e.g. apac.amazon.nova-lite-v1:0 and its ARN in our region
  inference_profile_id  = "${var.bedrock_geo}.${var.bedrock_model}"
  inference_profile_arn = "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:inference-profile/${local.inference_profile_id}"
}

# ---------------------------------------------------------------------------
# Data bucket: the Lambda saves raw/ and processed/ cost JSON here
# ---------------------------------------------------------------------------

resource "aws_s3_bucket" "data" {
  bucket = var.data_bucket_name
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket = aws_s3_bucket.data.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Keep cost history for a year, then delete it
resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    id     = "expire-after-1-year"
    status = "Enabled"

    filter {}

    expiration {
      days = 365
    }
  }
}

# ---------------------------------------------------------------------------
# #29 Slack credentials: Terraform creates the secret, but NOT its value.
# A value set in Terraform would be stored in plain text in the state file, so
# it is set once with the AWS CLI instead. Cost: $0.40 per secret per month.
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "slack" {
  name        = "${var.project}/${var.environment}/slack" # cloudguard-ai/dev/slack
  description = "Slack bot token, channel ID and (from #30) signing secret, as JSON"

  # If deleted by mistake, it can be restored for 7 days
  recovery_window_in_days = 7
}

# ---------------------------------------------------------------------------
# #31 Approval state: one item per anomaly that needs a decision.
# On-demand billing: a handful of writes a month costs effectively nothing.
# ---------------------------------------------------------------------------

resource "aws_dynamodb_table" "approvals" {
  name         = "${local.name_prefix}-approvals"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "anomaly_id" # "<date>#<service>"

  attribute {
    name = "anomaly_id"
    type = "S"
  }

  # DynamoDB deletes items after expires_at (free): approvals kept for 90 days
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }

  # Restore to any second in the last 35 days if something overwrites the table
  point_in_time_recovery {
    enabled = true
  }
}

# ---------------------------------------------------------------------------
# #12 IAM role for the cost-pull Lambda (least privilege)
# ---------------------------------------------------------------------------

data "aws_iam_policy_document" "cost_pull" {
  statement {
    sid     = "ReadCosts"
    effect  = "Allow"
    actions = ["ce:GetCostAndUsage", "cloudwatch:GetMetricStatistics"]
    # These two APIs don't support resource-level permissions, so "*" is required.
    # The actions themselves are still limited to read-only calls.
    resources = ["*"]
  }

  statement {
    sid     = "WriteCostData"
    effect  = "Allow"
    actions = ["s3:PutObject"]
    resources = [
      "${aws_s3_bucket.data.arn}/raw/*",
      "${aws_s3_bucket.data.arn}/processed/*",
    ]
  }

  # #31 Record new pending approvals (and read them back on a re-run)
  statement {
    sid       = "WritePendingApprovals"
    effect    = "Allow"
    actions   = ["dynamodb:PutItem", "dynamodb:GetItem"]
    resources = [aws_dynamodb_table.approvals.arn]
  }

  # #29 Read the Slack secret, and only that secret (AWS-managed key: no KMS permission needed)
  statement {
    sid       = "ReadSlackSecret"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.slack.arn]
  }

  # #24 LLM verdict: call ONE model, and only through ONE inference profile
  statement {
    sid       = "InvokeInferenceProfile"
    effect    = "Allow"
    actions   = ["bedrock:InvokeModel"] # Converse API needs this action
    resources = [local.inference_profile_arn]
  }

  statement {
    sid     = "InvokeModelViaProfileOnly"
    effect  = "Allow"
    actions = ["bedrock:InvokeModel"]
    # The profile may route to any APAC region, so the region is "*" ...
    resources = ["arn:aws:bedrock:*::foundation-model/${var.bedrock_model}"]

    # ... but only when the call comes through our inference profile
    condition {
      test     = "StringEquals"
      variable = "bedrock:InferenceProfileArn"
      values   = [local.inference_profile_arn]
    }
  }
}

module "lambda_role" {
  source = "../../modules/iam_lambda_role"

  role_name     = "${local.function_name}-role"
  function_name = local.function_name
  policy_json   = data.aws_iam_policy_document.cost_pull.json
}

# ---------------------------------------------------------------------------
# #13 Lambda that runs the cost pull
# ---------------------------------------------------------------------------

# #27 The code ships as a container image: scikit-learn and pydantic include
# compiled code, too big and platform-specific for a zip built on a Mac.
module "ecr" {
  source = "../../modules/ecr_repository"

  name                 = local.function_name
  function_name_prefix = local.name_prefix
}

module "cost_pull" {
  source = "../../modules/lambda_function"

  function_name = local.function_name
  image_uri     = "${module.ecr.repository_url}:${var.image_tag}"
  role_arn      = module.lambda_role.role_arn

  # Loading scikit-learn needs more memory than the zip did; Bedrock retries need more time
  memory_size = 512
  timeout     = 120

  environment_variables = {
    DATA_BUCKET      = aws_s3_bucket.data.bucket
    LLM_PROVIDER     = "bedrock"
    BEDROCK_MODEL_ID = local.inference_profile_id
    BEDROCK_REGION   = var.region
    SLACK_SECRET_ID  = aws_secretsmanager_secret.slack.name # the secret's name, not its value
    APPROVALS_TABLE  = aws_dynamodb_table.approvals.name
  }
}

# ---------------------------------------------------------------------------
# #14 Daily schedule: 9:00 am IST
# ---------------------------------------------------------------------------

module "daily_trigger" {
  source = "../../modules/eventbridge_schedule"

  name                = "${local.name_prefix}-daily-cost-pull"
  schedule_expression = "cron(0 9 * * ? *)"
  timezone            = "Asia/Kolkata"
  target_arn          = module.cost_pull.function_arn
}

# ---------------------------------------------------------------------------
# #30 Slack button clicks: a second Lambda (same image, different entry point)
# behind a public Function URL. Slack can't sign AWS requests, so the URL has
# no IAM auth; the function verifies Slack's HMAC signature on every request.
# ---------------------------------------------------------------------------

locals {
  actions_function_name = "${local.name_prefix}-slack-actions"
}

data "aws_iam_policy_document" "slack_actions" {
  statement {
    sid       = "ReadSlackSecret"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.slack.arn]
  }

  # #31 Record the decision (conditional update) and read it back
  statement {
    sid       = "RecordDecisions"
    effect    = "Allow"
    actions   = ["dynamodb:UpdateItem", "dynamodb:GetItem"]
    resources = [aws_dynamodb_table.approvals.arn]
  }

  # #32 Hand an approved item to the hard cap. This public-facing function can't
  # touch EC2 itself: it can only start the hard-cap function.
  statement {
    sid       = "StartHardCap"
    effect    = "Allow"
    actions   = ["lambda:InvokeFunction"]
    resources = [module.hard_cap.function_arn]
  }
}

# Its own role: this function can read the Slack secret and update approvals,
# nothing else (no Cost Explorer, no S3, no Bedrock)
module "slack_actions_role" {
  source = "../../modules/iam_lambda_role"

  role_name     = "${local.actions_function_name}-role"
  function_name = local.actions_function_name
  policy_json   = data.aws_iam_policy_document.slack_actions.json
}

module "slack_actions" {
  source = "../../modules/lambda_function"

  function_name = local.actions_function_name
  image_uri     = "${module.ecr.repository_url}:${var.image_tag}"
  image_command = ["slack_actions.lambda_handler"]
  role_arn      = module.slack_actions_role.role_arn

  memory_size = 256
  timeout     = 10 # Slack expects an answer within 3 seconds

  environment_variables = {
    SLACK_SECRET_ID   = aws_secretsmanager_secret.slack.name
    SLACK_APPROVERS   = var.slack_approvers
    APPROVALS_TABLE   = aws_dynamodb_table.approvals.name
    HARD_CAP_FUNCTION = module.hard_cap.function_name
  }
}

resource "aws_lambda_function_url" "slack_actions" {
  function_name      = module.slack_actions.function_name
  authorization_type = "NONE" # Slack signs requests itself; checked in code
}

# Since Oct 2025 a public Function URL needs BOTH permissions.
# Both apply only through the Function URL, not to direct invokes.
resource "aws_lambda_permission" "slack_url" {
  statement_id           = "AllowPublicFunctionUrl"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = module.slack_actions.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "slack_invoke_via_url" {
  statement_id             = "AllowInvokeViaFunctionUrl"
  action                   = "lambda:InvokeFunction"
  function_name            = module.slack_actions.function_name
  principal                = "*"
  invoked_via_function_url = true
}

# ---------------------------------------------------------------------------
# #32 Hard cap: carries out APPROVED actions. Dry-run unless hard_cap_mode is
# "enforce", and IAM only lets it touch resources tagged CloudGuard=allow.
# ---------------------------------------------------------------------------

locals {
  hard_cap_function_name = "${local.name_prefix}-hard-cap"
}

data "aws_iam_policy_document" "hard_cap" {
  statement {
    sid       = "ReadAndRecordApprovals"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.approvals.arn]
  }

  statement {
    sid       = "ReadSlackSecret"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.slack.arn]
  }

  # Describe calls don't support resource-level permissions, so "*" (read-only)
  statement {
    sid       = "FindResources"
    effect    = "Allow"
    actions   = ["ec2:DescribeInstances", "autoscaling:DescribeAutoScalingGroups"]
    resources = ["*"]
  }

  # Stop ONLY instances tagged CloudGuard=allow (also used by DryRun=True)
  statement {
    sid       = "StopOptedInInstances"
    effect    = "Allow"
    actions   = ["ec2:StopInstances"]
    resources = ["arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:instance/*"]

    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/CloudGuard"
      values   = ["allow"]
    }
  }

  # Resize ONLY Auto Scaling groups tagged CloudGuard=allow
  statement {
    sid       = "ScaleOptedInGroups"
    effect    = "Allow"
    actions   = ["autoscaling:SetDesiredCapacity"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/CloudGuard"
      values   = ["allow"]
    }
  }
}

module "hard_cap_role" {
  source = "../../modules/iam_lambda_role"

  role_name     = "${local.hard_cap_function_name}-role"
  function_name = local.hard_cap_function_name
  policy_json   = data.aws_iam_policy_document.hard_cap.json
}

module "hard_cap" {
  source = "../../modules/lambda_function"

  function_name = local.hard_cap_function_name
  image_uri     = "${module.ecr.repository_url}:${var.image_tag}"
  image_command = ["hard_cap.lambda_handler"]
  role_arn      = module.hard_cap_role.role_arn

  memory_size = 256
  timeout     = 60

  environment_variables = {
    HARD_CAP_MODE   = var.hard_cap_mode
    APPROVALS_TABLE = aws_dynamodb_table.approvals.name
    SLACK_SECRET_ID = aws_secretsmanager_secret.slack.name
  }
}
