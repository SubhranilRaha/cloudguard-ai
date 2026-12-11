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
