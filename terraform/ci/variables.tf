variable "project" {
  type    = string
  default = "cloudguard-ai"
}

variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "github_subject" {
  description = "owner@ID/repo@ID as GitHub puts it in the OIDC sub claim (IDs never change, unlike names)"
  type        = string
  default     = "SubhranilRaha@82709110/cloudguard-ai@1483173403"
}

variable "environment_prefix" {
  description = "Name prefix of everything the deploy role may manage (dev stack)"
  type        = string
  default     = "cloudguard-ai-dev"
}

variable "state_bucket_name" {
  description = "Terraform state bucket: the deploy role may use it, never delete or re-permission it"
  type        = string
  default     = "cloudguard-ai-tfstate-subhranil"
}

variable "data_bucket_name" {
  description = "Cost data bucket that the plan role must not read"
  type        = string
  default     = "cloudguard-ai-data-subhranil"
}
