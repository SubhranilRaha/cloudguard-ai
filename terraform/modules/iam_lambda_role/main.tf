# Reusable module: an IAM execution role for ONE Lambda function.
# - Only Lambda (in this account) can assume it
# - It can write logs only to its own function's log group
# - Everything else the function needs comes in as policy_json from the caller

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  # Log group ARN built from the function name: no account ID written in code
  log_group_arn = "arn:aws:logs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/lambda/${var.function_name}"
}

# Trust policy: who may assume this role
data "aws_iam_policy_document" "assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }

    # Only Lambda functions in this account (protects against the confused-deputy problem)
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "this" {
  name               = var.role_name
  assume_role_policy = data.aws_iam_policy_document.assume_role.json
}

# Logging: write only to this function's own log group (Terraform creates the group)
data "aws_iam_policy_document" "logs" {
  statement {
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${local.log_group_arn}:*"]
  }
}

resource "aws_iam_role_policy" "logs" {
  name   = "write-own-logs"
  role   = aws_iam_role.this.id
  policy = data.aws_iam_policy_document.logs.json
}

# The function's own permissions, passed in by the caller
resource "aws_iam_role_policy" "app" {
  name   = "app-permissions"
  role   = aws_iam_role.this.id
  policy = var.policy_json
}