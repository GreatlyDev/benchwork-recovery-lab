mock_provider "aws" {}

variables {
  account_id = "123456789012"
}

run "private_versioned_backups" {
  command = plan

  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.backups.block_public_acls,
      aws_s3_bucket_public_access_block.backups.ignore_public_acls,
      aws_s3_bucket_public_access_block.backups.block_public_policy,
      aws_s3_bucket_public_access_block.backups.restrict_public_buckets,
    ])
    error_message = "All four S3 Block Public Access controls must be enabled."
  }

  assert {
    condition     = one(aws_s3_bucket_ownership_controls.backups.rule).object_ownership == "BucketOwnerEnforced"
    error_message = "Disable object ACLs for lab backups."
  }

  assert {
    condition     = one(aws_s3_bucket_versioning.backups.versioning_configuration).status == "Enabled"
    error_message = "The restore must be able to request a specific backup version."
  }
}
