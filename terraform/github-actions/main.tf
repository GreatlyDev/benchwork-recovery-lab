terraform {
  required_version = ">= 1.10, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

variable "account_id" {
  type = string
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "bucket_name" {
  description = "Name output by the lab's bucket stack."
  type        = string
  validation {
    condition     = can(regex("^benchwork-recovery-[a-z0-9-]+$", var.bucket_name))
    error_message = "Use the name of the lab's private recovery bucket."
  }
}

variable "github_subject_prefix" {
  description = "The repository's sub_claim_prefix from GitHub's OIDC customization API."
  type        = string
  validation {
    condition     = can(regex("^repo:[A-Za-z0-9_.-]+@[0-9]+/[A-Za-z0-9_.-]+@[0-9]+$", var.github_subject_prefix))
    error_message = "Use the immutable prefix containing both the GitHub owner ID and repository ID."
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]
  default_tags {
    tags = { Project = "benchwork-recovery-lab" }
  }
}

locals {
  issuer     = "token.actions.githubusercontent.com"
  bucket_arn = "arn:aws:s3:::${var.bucket_name}"
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://${local.issuer}"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "drill" {
  name = "benchwork-scheduled-recovery"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Condition = { StringEquals = {
        "${local.issuer}:aud" = "sts.amazonaws.com"
        "${local.issuer}:sub" = "${var.github_subject_prefix}:ref:refs/heads/main"
      } }
    }]
  })
}

resource "aws_iam_role_policy" "backups" {
  name = "verify-and-restore-lab-backups"
  role = aws_iam_role.drill.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetBucketPublicAccessBlock", "s3:GetBucketVersioning"]
        Resource = local.bucket_arn
      },
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:GetObjectVersion"]
        Resource = "${local.bucket_arn}/drills/*/benchwork.dump"
      },
    ]
  })
}

output "role_arn" {
  value = aws_iam_role.drill.arn
}
