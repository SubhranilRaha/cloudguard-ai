# Reusable module: an SNS topic that CloudWatch alarms publish to, with an email
# subscription. Used once per region, because an alarm can only notify a topic
# in its own region (billing metrics live in us-east-1, Lambda metrics in ap-south-1).

data "aws_caller_identity" "current" {}

resource "aws_sns_topic" "this" {
  name = var.name
  # No KMS key on purpose: CloudWatch alarms can't publish to a topic encrypted
  # with the AWS-managed aws/sns key, and a customer key costs $1 a month.
}

# Only CloudWatch, from THIS account, may publish to the topic
data "aws_iam_policy_document" "topic" {
  statement {
    sid       = "AllowCloudWatchAlarms"
    effect    = "Allow"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.this.arn]

    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_sns_topic_policy" "this" {
  arn    = aws_sns_topic.this.arn
  policy = data.aws_iam_policy_document.topic.json
}

# AWS sends a confirmation email: nothing arrives until you click its link
resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.this.arn
  protocol  = "email"
  endpoint  = var.email
}
