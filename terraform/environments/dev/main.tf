# dev environment: wires the reusable modules together.

locals {
  name_prefix   = "${var.project}-${var.environment}" # e.g. cloudguard-ai-dev
  function_name = "${local.name_prefix}-cost-pull"    # the Lambda we create in #13
}

# ---------------------------------------------------------------------------
# #12 IAM role for the cost-pull Lambda (least privilege)
# ---------------------------------------------------------------------------

# What the function itself may do (logging permissions are added by the module)
data "aws_iam_policy_document" "cost_pull" {
  statement {
    sid     = "ReadCosts"
    effect  = "Allow"
    actions = ["ce:GetCostAndUsage", "cloudwatch:GetMetricStatistics"]
    # These two APIs don't support resource-level permissions, so "*" is required.
    # Least privilege comes from allowing only these two read-only actions.
    resources = ["*"]
  }
}

module "lambda_role" {
  source = "../../modules/iam_lambda_role"

  role_name     = "${local.function_name}-role"
  function_name = local.function_name
  policy_json   = data.aws_iam_policy_document.cost_pull.json
}