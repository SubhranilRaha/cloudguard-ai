variable "name" {
  description = "Repository name"
  type        = string
}

variable "function_name_prefix" {
  description = "Only Lambda functions whose names start with this may pull images"
  type        = string
}

variable "keep_images" {
  description = "How many images to keep; older ones are deleted automatically"
  type        = number
  default     = 3
}
