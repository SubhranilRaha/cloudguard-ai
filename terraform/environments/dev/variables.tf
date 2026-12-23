# Inputs for the dev environment. Defaults live here (not in a .tfvars file,
# which .gitignore excludes) because none of these values are secret.

variable "project" {
  description = "Project name, used in resource names and tags"
  type        = string
  default     = "cloudguard-ai"
}

variable "environment" {
  description = "Environment name (dev, prod)"
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "environment must be dev or prod."
  }
}

variable "region" {
  description = "AWS region for this environment"
  type        = string
  default     = "ap-south-1"
}

variable "bedrock_model" {
  description = "Bedrock foundation model the LLM verdict uses"
  type        = string
  default     = "amazon.nova-lite-v1:0"
}

variable "bedrock_geo" {
  description = "Cross-region inference profile prefix (apac, us, eu, global)"
  type        = string
  default     = "apac"

  validation {
    condition     = contains(["apac", "us", "eu", "global"], var.bedrock_geo)
    error_message = "bedrock_geo must be apac, us, eu or global."
  }
}

variable "data_bucket_name" {
  description = "Globally unique S3 bucket for cost data (no account ID in it)"
  type        = string
  default     = "cloudguard-ai-data-subhranil" # change if the name is taken
}

variable "image_tag" {
  description = "Image tag to deploy: the git commit SHA that scripts/build_and_push.sh pushed"
  type        = string
  # No default: every plan/apply must say which image it deploys (CI passes the commit SHA)

  validation {
    condition     = length(var.image_tag) > 0
    error_message = "image_tag must be the tag printed by scripts/build_and_push.sh."
  }
}

variable "slack_approvers" {
  description = "Comma-separated Slack user IDs allowed to approve (empty = anyone in the channel)"
  type        = string
  default     = "U0CRMNK26CS"
}

variable "hard_cap_mode" {
  description = "dry_run (default: report only) or enforce (really stop / scale down tagged resources)"
  type        = string
  default     = "dry_run"

  validation {
    condition     = contains(["dry_run", "enforce"], var.hard_cap_mode)
    error_message = "hard_cap_mode must be dry_run or enforce."
  }
}