output "plan_role_arn" {
  description = "Put this in the GitHub secret AWS_PLAN_ROLE_ARN (it contains the account ID: never in the README or a screenshot)"
  value       = aws_iam_role.plan.arn
}

output "deploy_role_arn" {
  description = "Put this in the GitHub environment secret AWS_DEPLOY_ROLE_ARN (contains the account ID)"
  value       = aws_iam_role.deploy.arn
}
