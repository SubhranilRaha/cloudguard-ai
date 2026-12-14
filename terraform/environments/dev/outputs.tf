output "function_name" {
  description = "Use with: aws lambda invoke --function-name <this> out.json"
  value       = module.cost_pull.function_name
}

output "log_group_name" {
  description = "Use with: aws logs tail <this> --since 10m"
  value       = module.cost_pull.log_group_name
}

output "data_bucket" {
  value = aws_s3_bucket.data.bucket
}

output "schedule_name" {
  value = module.daily_trigger.schedule_name
}

output "dlq_url" {
  value = module.daily_trigger.dlq_url
}

output "ecr_repository_name" {
  description = "Used by scripts/build_and_push.sh"
  value       = module.ecr.repository_name
}

output "slack_secret_name" {
  description = "Set its value with: aws secretsmanager put-secret-value --secret-id <this>"
  value       = aws_secretsmanager_secret.slack.name
}

output "slack_actions_url" {
  description = "Paste into the Slack app: Interactivity & Shortcuts > Request URL"
  value       = aws_lambda_function_url.slack_actions.function_url
}

output "approvals_table" {
  value = aws_dynamodb_table.approvals.name
}
