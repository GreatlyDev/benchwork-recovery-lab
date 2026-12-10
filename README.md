# Benchwork recovery lab

Can a restored PostgreSQL database give the next open workshop seat to the right visitor? This lab uses the three-seat queue from [Benchwork](https://github.com/GreatlyDev/workshop-waitlist) and fictional visitors to answer that question.

Each feature starts on its own branch and reaches `main` through a pull request.

## Live S3 restore result

On December 9, 2026, the drill recovered all six sample reservations from a versioned S3 backup in `us-east-1`. After removing the source database and its local dump, the drill downloaded the 6,743-byte archive, checked its SHA-256, and restored it into a fresh PostgreSQL 17 container. The download, restore, and verification of the six original positions took 5.11 seconds in this run.

| Checkpoint | Confirmed visitors | Waitlist, front to back |
| --- | --- | --- |
| Immediately after restore | first, second, third | fourth, fifth, sixth |
| After seventh joined and second canceled | first, third, fourth | fifth, sixth, seventh |

## Sample queue

The lab uses [Benchwork's PostgreSQL migration at bdc920d](https://github.com/GreatlyDev/workshop-waitlist/blob/bdc920d95f5c31122d5781f4cd79acf037000e34/db/001_workshop.sql). The seed calls the same reservation function as the app. One early visitor cancels, leaving a gap in the queue IDs. The remaining visitors have these places.

| Confirmed seats, in order | Waitlist, in order |
| --- | --- |
| first, second, third | fourth, fifth, sixth |

The sample uses synthetic tokens. Every registration has Benchwork's original 30-minute expiry.

## Run the drill

Start Docker with Linux containers and install Python 3.9 or later. From the repo root, run:

```sh
python drill.py
```

The script starts PostgreSQL 17, seeds the queue, and writes a custom-format `pg_dump` archive and SHA-256 checksum to a new folder under `artifacts/`. It removes the source container before it starts a second server. Both servers accept connections only inside their own container.

On the empty target, `pg_restore` runs in one transaction. The drill compares all six rows with the source, including queue IDs, token hashes and expiry timestamps. It checks each visitor's seat or waitlist position through Benchwork's SQL function. Then it registers a seventh visitor and cancels the second visitor's seat. The fourth visitor must move into the open seat, with fifth, sixth and seventh still waiting in that order.

A passing run writes `report.json` beside the archive. The elapsed time starts after source removal and ends once the restored rows and visitor positions pass. It includes starting the replacement server. Absolute expiry timestamps survive recovery, so a later restore of the same archive will show expired registrations once their original 30 minutes have passed.

## Restore from a private S3 bucket

Sign in to the intended AWS account with AWS CLI v2, and select the same profile and region for Terraform and the drill. The example below uses PowerShell and `us-east-1`. It requires Terraform 1.10 or later in the 1.x series.

```powershell
$env:AWS_PROFILE = "benchwork-personal"
$env:AWS_REGION = "us-east-1"
aws sts get-caller-identity
$env:TF_VAR_account_id = Read-Host "Intended 12-digit AWS account ID"
$env:TF_VAR_region = $env:AWS_REGION
terraform -chdir=terraform init
terraform -chdir=terraform plan '-out=lab.tfplan'
terraform -chdir=terraform apply lab.tfplan
$bucket = terraform -chdir=terraform output -raw bucket_name
python drill.py --s3-bucket $bucket
```

Terraform creates a versioned bucket with all four public access blocks, ACLs disabled, default SSE-S3 encryption, and a policy requiring HTTPS. The drill checks the owner, public access blocks and versioning before uploading. It writes the archive under a unique key in `drills/`, verifies the S3 upload checksum and removes its original local dump. After the source server is gone, it downloads the recorded S3 version into a new file. Its bytes must match the original SHA-256 before PostgreSQL can restore them. The same seat-order and promotion checks run against the restored database. The local report includes the S3 object key and version ID.

S3 storage and requests use standard AWS pricing. The lifecycle rule expires current backups after seven days and removes noncurrent versions after one more day. S3 processes expirations asynchronously. Keep the local Terraform state for later management. To retire the lab, empty all versions and delete markers from its bucket, then review and run `terraform -chdir=terraform destroy`. Terraform refuses to delete a nonempty bucket.

## Restore an older S3 version

Keep the original private `report.json` from the S3 drill. It records the bucket, key, version ID and archive SHA-256. While that version is retained in S3, you can replay it in a fresh PostgreSQL 17 container, even if the original database and local dump are gone. From the repo root, with Docker running and the lab AWS profile selected:

```powershell
$receipt = Read-Host "Path to the original S3 drill report.json"
python restore_retained.py --receipt $receipt
```

The replay downloads the exact object version and verifies its bytes against both S3's checksum and the original report. It checks all six saved queue IDs and visitor identities, including the gap left by the canceled registration. It then calls the app's status function for each visitor. A backup older than the 30-minute registration window should still contain the original seats and waitlist, with all six reservations expired in the app.

To run the same check on GitHub, set the masked receipt and dispatch from `main`. The workflow requires the digest of the selected archive and requests an AWS session scoped to reading lab object versions. The run publishes the backup timestamp, digest, saved queue and current availability. [Retained restore runs](https://github.com/GreatlyDev/benchwork-recovery-lab/actions/workflows/retained-s3-restore.yml)

```powershell
$original = Get-Content -Raw -LiteralPath $receipt | ConvertFrom-Json
$selection = @{s3=$original.s3; archive_sha256=$original.archive_sha256} | ConvertTo-Json -Depth 4 -Compress
$selection | gh secret set RECOVERY_RETAINED_RECEIPT
gh workflow run retained-s3-restore.yml --ref main -f "archive_sha256=$($original.archive_sha256)"
```

## Weekly live drill

Every Monday at 09:17 UTC, GitHub Actions seeds the sample database, backs it up to S3 and restores that exact object version into a new PostgreSQL container. The job fails if the archive checksum, any reservation, any waitlist position or the promotion after cancellation changes. To run it on demand, select **Run workflow** on `main`. Each successful run publishes the queue order in its summary and keeps a JSON report for 14 days. [Live S3 recovery runs](https://github.com/GreatlyDev/benchwork-recovery-lab/actions/workflows/live-s3-recovery.yml)

The runner requests a 15-minute AWS session through GitHub OIDC. The role trusts the repository's immutable owner and repository IDs on `main`. It can check the lab bucket's public access and versioning settings, write a drill archive and retrieve an archive by version.

The IAM configuration has its own Terraform state under `terraform/github-actions`. For initial setup in an account without a GitHub OIDC provider, use the AWS profile, region and account ID from the bucket setup above. Run these commands from the repository root with the GitHub CLI signed in:

```powershell
$repo = gh repo view --json nameWithOwner --jq '.nameWithOwner'
$env:TF_VAR_bucket_name = terraform -chdir=terraform output -raw bucket_name
$env:TF_VAR_github_subject_prefix = gh api "repos/$repo/actions/oidc/customization/sub" --jq '.sub_claim_prefix'
terraform -chdir=terraform/github-actions init
terraform -chdir=terraform/github-actions plan '-out=scheduled.tfplan'
terraform -chdir=terraform/github-actions apply scheduled.tfplan
$role = terraform -chdir=terraform/github-actions output -raw role_arn
gh secret set RECOVERY_AWS_ROLE_ARN --repo $repo --body $role
gh variable set RECOVERY_AWS_REGION --repo $repo --body $env:AWS_REGION
gh secret set RECOVERY_S3_BUCKET --repo $repo --body $env:TF_VAR_bucket_name
```

To pause the weekly runs, open the live workflow in GitHub Actions and select **Disable workflow** from its menu.

### Recovery failure alerts

The first live recovery failure opens an issue with a link to the failed attempt. Each consecutive failed run adds its own link as a comment on the same open issue. Retrying an already recorded run leaves its entry in place. After a healthy live S3 restore verifies the queue and promotion, the bot posts the passing attempt and closes the issue as completed. A later failure starts a new issue.

To test the full sequence, select **Run workflow** on `main` three times, waiting for each run to finish. Choose `restore-target` first to make `pg_restore` fail on a missing database. Choose `waitlist-order` next to move visitor 4 from first to third on the restored waitlist. Check that both run links appear on one open issue. Finally, choose `none` and verify that the healthy run closes that issue. Both failure tests use disposable databases and leave the S3 archives intact. Scheduled runs always use `none`.

## Inspect a CI run

[GitHub Actions](https://github.com/GreatlyDev/benchwork-recovery-lab/actions/workflows/recovery.yml) runs the same drill on pull requests and merges to `main`. Open a run summary for its seat order, promotion result, elapsed time and archive checksum. Each successful run keeps its JSON report for 14 days. To repeat the drill from GitHub, open the workflow and select **Run workflow**.
