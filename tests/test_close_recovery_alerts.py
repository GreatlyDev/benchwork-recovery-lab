import json
import unittest
from unittest.mock import patch

import close_recovery_alerts as alerts


class RecoveryClosureTests(unittest.TestCase):
    verified = "2026-12-09T12:00:00Z"
    run_url = "https://github.com/example/lab/actions/runs/12345/attempts/1"
    issue = {"state": "open", "user": {"login": alerts.BOT}, "created_at": "2026-12-09T11:00:00Z",
             "body": "Failure details\n\n<!-- live-s3-recovery-run=12344 -->", "number": 10}

    def test_only_older_open_bot_recovery_alerts_are_eligible(self):
        self.assertTrue(alerts.is_recovery_alert(self.issue, self.verified))
        for change in ({"state": "closed"}, {"user": {"login": "maintainer"}}, {"pull_request": {}},
                       {"body": "Another workflow failed"}, {"created_at": "2026-12-09T13:00:00Z"}):
            with self.subTest(change=change):
                self.assertFalse(alerts.is_recovery_alert({**self.issue, **change}, self.verified))

    @patch("close_recovery_alerts.subprocess.run")
    @patch("close_recovery_alerts.list_records")
    def test_retried_closure_preserves_a_later_failure_on_the_same_issue(self, records, write):
        later_failure = {"user": {"login": alerts.BOT}, "created_at": "2026-12-09T13:00:00Z",
                         "body": "Second failure\n\n<!-- live-s3-recovery-run=12346 -->"}
        records.side_effect = [[self.issue], [later_failure]]
        alerts.close_alerts("example/lab", self.verified, self.run_url)
        write.assert_not_called()

    @patch("close_recovery_alerts.subprocess.run")
    @patch("close_recovery_alerts.list_records")
    def test_retry_after_comment_posts_only_closes_the_issue(self, records, write):
        records.side_effect = [[self.issue], []]
        alerts.close_alerts("example/lab", self.verified, self.run_url)
        post, close = write.call_args_list
        evidence = json.loads(post.kwargs["input"])["body"]
        self.assertIn(f"]({self.run_url})", evidence)
        self.assertIn("state=closed", close.args[0])
        self.assertIn("repos/example/lab/issues/10", close.args[0])

        write.reset_mock()
        records.side_effect = [[self.issue], [{"user": {"login": alerts.BOT}, "body": evidence}]]
        alerts.close_alerts("example/lab", self.verified, self.run_url)
        self.assertEqual(write.call_args_list, [close])
