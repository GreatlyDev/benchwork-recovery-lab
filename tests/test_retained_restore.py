import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import restore_retained as retained


class RetainedRestoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.receipt = Path(directory.name) / "report.json"
        self.original = {"s3": {"bucket": "lab", "key": "drills/example/benchwork.dump", "version_id": "v1"},
                         "archive_sha256": hashlib.sha256(b"original").hexdigest()}
        self.receipt.write_text(json.dumps(self.original), encoding="utf-8")

    @patch("restore_retained.aws")
    def test_selecting_a_different_archive_stops_before_aws(self, aws):
        with self.assertRaisesRegex(RuntimeError, "selected receipt SHA-256"):
            retained.replay(self.receipt, "0" * 64)
        aws.assert_not_called()

    def test_unversioned_receipt_is_rejected(self):
        self.original["s3"]["version_id"] = "null"
        self.receipt.write_text(json.dumps(self.original), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "version ID"):
            retained.read_receipt(self.receipt)

    @patch("restore_retained.snapshot")
    def test_expired_rows_still_have_to_match_the_archived_order(self, snapshot):
        names = ["first", "second", "third", "fifth", "fourth", "sixth"]
        snapshot.return_value = "\n".join(
            f"{queue_id}|{hashlib.sha256(name.encode()).hexdigest()}|2020-01-01"
            for queue_id, name in zip([1, 2, 4, 5, 6, 7], names))
        with self.assertRaisesRegex(RuntimeError, "archived visitors in queue order"):
            retained.verify_restored_queue("target")

    @patch("restore_retained.fresh_server")
    @patch("restore_retained.download_backup")
    @patch("restore_retained.aws", return_value={"Account": "123456789012"})
    def test_mismatched_archive_never_reaches_postgres(self, aws, download, server):
        def deliver(backup, destination):
            self.assertEqual(backup, {**self.original["s3"], "owner": "123456789012"})
            destination.write_bytes(b"wrong archive")
            return {}
        download.side_effect = deliver
        with self.assertRaisesRegex(RuntimeError, "archive SHA-256"):
            retained.replay(self.receipt)
        server.assert_not_called()
