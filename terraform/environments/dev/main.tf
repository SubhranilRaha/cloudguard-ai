# dev environment: wires the reusable modules together.

locals {
  name_prefix   = "${var.project}-${var.environment}" # e.g. cloudguard-ai-dev
  function_name = "${local.name_prefix}-cost-pull"
}

# ---------------------------------------------------------------------------
# #13 Data bucket: the Lambda saves raw/ and processed/ cost JSON here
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
# #12 IAM role for the cost-pull Lambda (least privilege)
# ---------------------------------------------------------------------------

data "aws_iam_policy_document" "cost_pull" {
  statement {
    sid     = "ReadCosts"
    effect  = "Allow"
    actions = ["ce:GetCostAndUsage", "cloudwatch:GetMetricStatistics"]
    # These two APIs don't support resource-level permissions, so "*" is required.
    # Least privilege comes from allowing only these two read-only actions.
    resources = ["*"]
  }

  # Added in #13: write only to the two folders the Lambda uses
  statement {
    sid     = "WriteCostData"
    effect  = "Allow"
    actions = ["s3:PutObject"]
    resources = [
      "${aws_s3_bucket.data.arn}/raw/*",
      "${aws_s3_bucket.data.arn}/processed/*",
    ]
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

module "cost_pull" {
  source = "../../modules/lambda_function"

  function_name = local.function_name
  source_dir    = "${path.root}/../../../src" # repo-root/src
  handler       = "handler.lambda_handler"
  role_arn      = module.lambda_role.role_arn

  environment_variables = {
    DATA_BUCKET = aws_s3_bucket.data.bucket
  }
}

# ---------------------------------------------------------------------------
# #14 Daily schedule: 9:00 am IST
# ---------------------------------------------------------------------------

module "daily_trigger" {
  source = "../../modules/eventbridge_schedule"

  name                = "${local.name_prefix}-daily-cost-pull"
  schedule_expression = "cron(0 9 * * ? *)" # minute hour day-of-month month day-of-week year
  timezone            = "Asia/Kolkata"
  target_arn          = module.cost_pull.function_arn
}