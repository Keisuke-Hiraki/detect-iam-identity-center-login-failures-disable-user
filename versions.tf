terraform {
  required_version = ">= 1.6.0, < 2.0.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }
}

provider "aws" {
  profile             = var.profile
  region              = var.region
  allowed_account_ids = [var.account_id]
  default_tags {
    tags = { Project = local.name, ManagedBy = "Terraform" }
  }
}
