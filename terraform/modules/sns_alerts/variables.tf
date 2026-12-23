variable "name" {
  description = "Topic name"
  type        = string
}

variable "email" {
  description = "Where alarm emails go (set in terraform.tfvars, which git ignores)"
  type        = string
  sensitive   = true
}
