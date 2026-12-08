# Bootstrap: creates the S3 bucket that stores Terraform state for CloudGuard AI.
#
# This folder uses LOCAL state on purpose (the bucket can't store the state of
# its own creation). Run it once; the main stack in ../ then uses the bucket.
# terraform.tfstate here is ignored by .gitignore (*.tfstate).

terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "cloudguard-ai"
      Environment = "dev"
      Owner       = "subhranil"
      ManagedBy   = "terraform"
    }
  }
}

variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "state_bucket_name" {
  description = "Globally unique S3 bucket name for Terraform state (no account ID in it)"
  type        = string
  default     = "cloudguard-ai-tfstate-subhranil" # change if the name is taken
}

resource "aws_s3_bucket" "tf_state" {
  bucket = var.state_bucket_name

  # Losing state means Terraform forgets what it manages, so block accidental deletes
  lifecycle {
    prevent_destroy = true
  }
}

# Keep every old version of the state file, so a bad apply can be rolled back
resource "aws_s3_bucket_versioning" "tf_state" {
  bucket = aws_s3_bucket.tf_state.id

  versioning_configuration {
    status = "Enabled"
  }
}

# Encrypt state at rest; SSE-S3 (AES256) is free, unlike a customer-managed KMS key
resource "aws_s3_bucket_server_side_encryption_configuration" "tf_state" {
  bucket = aws_s3_bucket.tf_state.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# State can contain secrets: never allow public access
resource "aws_s3_bucket_public_access_block" "tf_state" {
  bucket = aws_s3_bucket.tf_state.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Delete old state versions after 90 days so the bucket doesn't grow forever
resource "aws_s3_bucket_lifecycle_configuration" "tf_state" {
  bucket = aws_s3_bucket.tf_state.id

  rule {
    id     = "expire-old-state-versions"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 90
    }
  }
}

output "state_bucket_name" {
  value = aws_s3_bucket.tf_state.bucket
}