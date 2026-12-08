output "lambda_role_name" {
  description = "IAM role the cost-pull Lambda runs as"
  value       = module.lambda_role.role_name
}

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