variable "project" {
  type        = string
  default     = "observability-full-stack"
  description = "Project name used as prefix for resources"
}

variable "environment" {
  type    = string
  default = "dev"
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, prod"
  }
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "data_bucket_name" {
  type        = string
  description = "Globally unique S3 bucket name for the medallion layers"
}

variable "anthropic_api_key_ssm_name" {
  type        = string
  default     = "/observability-full-stack/anthropic-api-key"
  description = "SSM Parameter Store name that holds the Anthropic API key"
}

variable "lambda_image_uri" {
  type        = string
  description = "ECR image URI for the agent Lambda (e.g. .../agent:latest)"
}

variable "expose_function_url" {
  type    = bool
  default = true
}
