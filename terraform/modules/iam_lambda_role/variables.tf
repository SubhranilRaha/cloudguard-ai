variable "role_name" {
  description = "Name of the IAM role"
  type        = string
}

variable "function_name" {
  description = "Name of the Lambda function that will use this role (scopes log permissions)"
  type        = string
}

variable "policy_json" {
  description = "IAM policy JSON with the function's own permissions (build it with aws_iam_policy_document)"
  type        = string
}