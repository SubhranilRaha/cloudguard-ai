output "role_arn" {
  description = "ARN of the role, passed to the Lambda function"
  value       = aws_iam_role.this.arn
}

output "role_name" {
  description = "Name of the role, for attaching more policies later (e.g. Bedrock in #23)"
  value       = aws_iam_role.this.name
}