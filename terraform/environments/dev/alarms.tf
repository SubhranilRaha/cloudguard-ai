# ---------------------------------------------------------------------------
# #33 Alarms, emailed through SNS:
#   - AWS spend (month to date) above a threshold          (us-east-1)
#   - any error in each of the three Lambdas               (ap-south-1)
#   - a failed scheduled run waiting in the dead-letter queue
# 6 alarms, inside CloudWatch's 10 free alarms. SNS email: first 1,000 a month free.
# ---------------------------------------------------------------------------

variable "alert_email" {
  description = "Where alarm emails go. Set it in terraform.tfvars (git ignores *.tfvars)"
  type        = string
  sensitive   = true
}

variable "monthly_spend_alarm_usd" {
  description = "Alarm when this month's estimated AWS charges pass this amount (USD, before GST)"
  type        = number
  default     = 5
}

# Billing metrics exist only in us-east-1, so the billing alarm and its topic live there
provider "aws" {
  alias  = "us_east_1"
  region = "us-east-1"

  default_tags {
    tags = {
      Project     = var.project
      Environment = var.environment
      Owner       = "subhranil"
      ManagedBy   = "terraform"
    }
  }
}

module "alerts" {
  source = "../../modules/sns_alerts"

  name  = "${local.name_prefix}-alerts"
  email = var.alert_email
}

module "billing_alerts" {
  source    = "../../modules/sns_alerts"
  providers = { aws = aws.us_east_1 }

  name  = "${local.name_prefix}-billing-alerts"
  email = var.alert_email
}

resource "aws_cloudwatch_metric_alarm" "spend" {
  provider = aws.us_east_1

  alarm_name        = "${local.name_prefix}-monthly-spend"
  alarm_description = "Estimated AWS charges this month passed USD ${var.monthly_spend_alarm_usd}"
  namespace         = "AWS/Billing"
  metric_name       = "EstimatedCharges"
  dimensions        = { Currency = "USD" }

  statistic           = "Maximum" # month-to-date total, so the highest point is the current bill
  period              = 21600     # AWS publishes it about every 6 hours
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.monthly_spend_alarm_usd
  treat_missing_data  = "notBreaching"

  alarm_actions = [module.billing_alerts.topic_arn]
}

locals {
  watched_functions = {
    cost_pull     = module.cost_pull.function_name
    slack_actions = module.slack_actions.function_name
    hard_cap      = module.hard_cap.function_name
  }
}

resource "aws_cloudwatch_metric_alarm" "lambda_errors" {
  for_each = local.watched_functions

  alarm_name        = "${each.value}-errors"
  alarm_description = "${each.value} failed at least once in 5 minutes. Check its logs."
  namespace         = "AWS/Lambda"
  metric_name       = "Errors"
  dimensions        = { FunctionName = each.value }

  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  treat_missing_data  = "notBreaching" # no invocations means no errors

  alarm_actions = [module.alerts.topic_arn]
  ok_actions    = [module.alerts.topic_arn] # also email when it recovers
}

# EventBridge Scheduler puts a run here after its retries fail
resource "aws_cloudwatch_metric_alarm" "dlq" {
  alarm_name        = "${local.name_prefix}-schedule-dlq"
  alarm_description = "A scheduled cost-pull run failed after retries and is waiting in the dead-letter queue."
  namespace         = "AWS/SQS"
  metric_name       = "ApproximateNumberOfMessagesVisible"
  dimensions        = { QueueName = element(split(":", module.daily_trigger.dlq_arn), 5) }

  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  alarm_actions = [module.alerts.topic_arn]
}

output "alarm_names" {
  value = concat(
    [aws_cloudwatch_metric_alarm.spend.alarm_name, aws_cloudwatch_metric_alarm.dlq.alarm_name],
    [for a in aws_cloudwatch_metric_alarm.lambda_errors : a.alarm_name],
  )
}
