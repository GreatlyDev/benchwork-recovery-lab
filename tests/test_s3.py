import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import drill


class BackupStorageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.archive = Path(self.directory.name) / "sample.dump"
        self.archive.write_bytes(b"sample")
        self.digest = hashlib.sha256(b"sample").hexdigest()
        self.block = dict.fromkeys(("BlockPublicAcls", "IgnorePublicAcls",
                                    "BlockPublicPolicy", "RestrictPublicBuckets"), True)
        self.account = {"Account": "123456789012"}

    @patch("drill.aws")
    def test_public_access_setting_aborts_before_upload(self, aws):
        self.block["RestrictPublicBuckets"] = False
        aws.side_effect = [self.account, {"PublicAccessBlockConfiguration": self.block}]
        with self.assertRaisesRegex(RuntimeError, "Public Access"):
            drill.upload_backup("sample-bucket", self.archive, self.digest)
        self.assertEqual(aws.call_count, 2)

    @patch("drill.aws")
    def test_upload_requires_real_version_and_matching_checksum(self, aws):
        prefix = [self.account, {"PublicAccessBlockConfiguration": self.block}, {"Status": "Enabled"}]
        checksum = base64.b64encode(bytes.fromhex(self.digest)).decode("ascii")
        for result, error in [({"ChecksumSHA256": "different"}, "checksum"),
                              ({"ChecksumSHA256": checksum, "VersionId": "null"}, "version ID")]:
            with self.subTest(error=error):
                aws.side_effect = [*prefix, result]
                with self.assertRaisesRegex(RuntimeError, error):
                    drill.upload_backup("sample-bucket", self.archive, self.digest)

    @patch("drill.aws")
    def test_download_requests_and_checks_exact_version(self, aws):
        backup = {"bucket": "sample-bucket", "key": "drills/sample.dump",
                  "version_id": "v1", "owner": self.account["Account"]}
        aws.return_value = {"VersionId": "v2"}
        with self.assertRaisesRegex(RuntimeError, "downloaded S3 version"):
            drill.download_backup(backup, self.archive)
        aws.assert_called_once_with("s3api", "get-object", "--bucket", "sample-bucket",
                                    "--key", "drills/sample.dump", "--version-id", "v1",
                                    "--expected-bucket-owner", "123456789012",
                                    "--checksum-mode", "ENABLED", str(self.archive))
