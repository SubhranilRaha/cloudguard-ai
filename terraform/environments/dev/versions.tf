# dev environment: Terraform version, providers and the remote state backend.
# Each environment (dev, later prod) has its own folder and its own state file.

terraform {
  required_version = ">= 1.10" # needed for native S3 state locking (use_lockfile)

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }

  # Backend blocks can't use variables, so these values are written out.
  # The bucket must already exist: create it with terraform/bootstrap first.
  backend "s3" {
    bucket       = "cloudguard-ai-tfstate-subhranil" # same name as in bootstrap
    key          = "cloudguard-ai/dev/terraform.tfstate"
    region       = "ap-south-1"
    encrypt      = true
    use_lockfile = true # S3-native locking: no DynamoDB lock table needed
  }
}

provider "aws" {
  region = var.region # providers can use variables; backend blocks can't

  # Every resource this stack creates gets these tags automatically
  default_tags {
    tags = {
      Project     = var.project
      Environment = var.environment
      Owner       = "subhranil"
      ManagedBy   = "terraform"
    }
  }
}