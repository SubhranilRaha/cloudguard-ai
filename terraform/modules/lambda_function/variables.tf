variable "function_name" {
  description = "Name of the Lambda function"
  type        = string
}

variable "image_uri" {
  description = "ECR image URI (<repo-url>:<tag>). Set this for a container-image function"
  type        = string
  default     = null
}

variable "image_command" {
  description = "Override the image's CMD, e.g. [\"slack_actions.lambda_handler\"] (image only)"
  type        = list(string)
  default     = null
}

variable "source_dir" {
  description = "Folder with the Python code to zip (zip functions only)"
  type        = string
  default     = null
}

variable "handler" {
  description = "Entry point, as <file>.<function> (zip only; an image sets it in CMD)"
  type        = string
  default     = "handler.lambda_handler"
}

variable "runtime" {
  description = "Lambda runtime (zip only; an image's base image sets it)"
  type        = string
  default     = "python3.12"
}

variable "architectures" {
  description = "arm64 (Graviton) is cheaper than x86_64 for the same work"
  type        = list(string)
  default     = ["arm64"]
}

variable "role_arn" {
  description = "Execution role ARN (from the iam_lambda_role module)"
  type        = string
}

variable "timeout" {
  description = "Maximum run time in seconds"
  type        = number
  default     = 60
}

variable "memory_size" {
  description = "Memory in MB (CPU scales with it)"
  type        = number
  default     = 256
}

variable "environment_variables" {
  description = "Environment variables for the function (never secrets: those go in Secrets Manager)"
  type        = map(string)
  default     = {}
}

variable "log_retention_days" {
  description = "How long CloudWatch keeps the logs"
  type        = number
  default     = 14
}

variable "log_level" {
  description = "Application log level: DEBUG, INFO, WARN or ERROR"
  type        = string
  default     = "INFO"
}

variable "system_log_level" {
  description = "Lambda platform log level. INFO keeps the per-invoke platform.report (duration, max memory, init time)"
  type        = string
  default     = "INFO"
}
