output "plan_role_arn" {
  description = "Put this in the GitHub secret AWS_PLAN_ROLE_ARN (it contains the account ID: never in the README or a screenshot)"
  value       = aws_iam_role.plan.arn
}
