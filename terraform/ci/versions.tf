terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Same state bucket, its own key
  backend "s3" {
    bucket       = "cloudguard-ai-tfstate-subhranil"
    key          = "cloudguard-ai/ci/terraform.tfstate"
    region       = "ap-south-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = var.project
      Environment = "ci"
      Owner       = "subhranil"
      ManagedBy   = "terraform"
    }
  }
}
