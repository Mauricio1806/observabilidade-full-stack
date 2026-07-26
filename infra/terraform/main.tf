terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
  }
  # Configure remote state in a real deployment
  # backend "s3" { bucket = "..." key = "..." region = "..." }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project     = "observability-full-stack"
      Owner       = "mauricio-behrens"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_region"          "current" {}

locals {
  name_prefix = "${var.project}-${var.environment}"
  account_id  = data.aws_caller_identity.current.account_id
}
