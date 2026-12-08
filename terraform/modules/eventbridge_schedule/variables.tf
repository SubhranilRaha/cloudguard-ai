variable "name" {
  description = "Schedule name (also used for its role and DLQ)"
  type        = string
}

variable "schedule_expression" {
  description = "cron(...) or rate(...) expression"
  type        = string
}

variable "timezone" {
  description = "Time zone the cron expression is written in"
  type        = string
  default     = "Asia/Kolkata"
}

variable "target_arn" {
  description = "ARN of the Lambda function to invoke"
  type        = string
}

variable "max_retries" {
  description = "Retries before the event goes to the DLQ"
  type        = number
  default     = 2
}

variable "max_event_age_seconds" {
  description = "Give up retrying after this many seconds"
  type        = number
  default     = 3600
}