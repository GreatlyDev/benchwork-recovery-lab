mock_provider "aws" {
  mock_resource "aws_iam_openid_connect_provider" {
    defaults = { arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com" }
  }
}

variables {
  account_id            = "123456789012"
  bucket_name           = "benchwork-recovery-test"
  github_subject_prefix = "repo:example@123/lab@456"
}

run "main_branch_can_only_use_lab_archives" {
  assert {
    condition = jsondecode(aws_iam_role.drill.assume_role_policy).Statement[0].Condition.StringEquals == {
      "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
      "token.actions.githubusercontent.com:sub" = "repo:example@123/lab@456:ref:refs/heads/main"
    }
    error_message = "Only the intended repository's main branch may assume the role."
  }

  assert {
    condition = jsondecode(aws_iam_role_policy.backups.policy).Statement == [
      {
        Effect   = "Allow"
        Action   = ["s3:GetBucketPublicAccessBlock", "s3:GetBucketVersioning"]
        Resource = "arn:aws:s3:::benchwork-recovery-test"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:GetObjectVersion"]
        Resource = "arn:aws:s3:::benchwork-recovery-test/drills/*/benchwork.dump"
      },
    ]
    error_message = "The drill needs bucket settings and versioned archive access only."
  }
}
