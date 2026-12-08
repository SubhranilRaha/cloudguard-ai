output "lambda_role_name" {
  description = "IAM role the cost-pull Lambda will run as"
  value       = module.lambda_role.role_name
}