"""Close open live S3 alerts after a verified restore on main."""

import json
import os
import re
import subprocess


BOT = "github-actions[bot]"
ALERT_MARKER = re.compile(r"^<!-- live-s3-recovery-run=[0-9]+ -->\r?$", re.MULTILINE)


def list_records(endpoint):
    pages = subprocess.check_output(["gh", "api", "--paginate", "--slurp", endpoint])
    return [record for page in json.loads(pages) for record in page]


def is_failure_record(record):
    return ((record.get("user") or {}).get("login") == BOT
            and ALERT_MARKER.search(record.get("body") or "") is not None)


def is_recovery_alert(issue, verified_at):
    # Both timestamps use GitHub's UTC format with second precision. A retried
    # closure job must not resolve a failure that occurred after its proof.
    return (issue["state"] == "open" and "pull_request" not in issue
            and issue["created_at"] <= verified_at and is_failure_record(issue))


def close_alerts(repo, verified_at, run_url):
    if not verified_at or not run_url:
        raise ValueError("Missing verification time or run URL from the recovery job")
    endpoint = f"repos/{repo}/issues"
    # Finish paginating before closing anything and changing the open issue list.
    issues = list_records(f"{endpoint}?state=open&creator=github-actions%5Bbot%5D&per_page=100")
    evidence = (f"The [live S3 restore]({run_url}) passed. Visitors 4, 5 and 6 returned to the "
                "waitlist in order. After visitor 2 canceled, visitor 4 took the open seat and "
                "visitors 5, 6 and 7 remained in line.")
    for issue in issues:
        if not is_recovery_alert(issue, verified_at):
            continue
        number = issue["number"]
        comments = f"{endpoint}/{number}/comments"
        history = list_records(f"{comments}?per_page=100")
        if any(is_failure_record(comment) and comment["created_at"] > verified_at for comment in history):
            print(f"Keeping recovery alert #{number} open for a failure reported after this restore")
            continue
        # If closing fails after the comment posts, a retry can reuse the evidence.
        if not any((comment.get("user") or {}).get("login") == BOT and evidence == comment["body"]
                   for comment in history):
            subprocess.run(["gh", "api", comments, "--method", "POST", "--input", "-", "--silent"],
                           input=json.dumps({"body": evidence}), text=True, check=True)
        subprocess.run(["gh", "api", f"{endpoint}/{number}", "--method", "PATCH", "--silent",
                        "-f", "state=closed", "-f", "state_reason=completed"], check=True)
        print(f"Closed recovery alert #{number} after {run_url}")


if __name__ == "__main__":
    close_alerts(os.environ["GITHUB_REPOSITORY"], os.environ["VERIFIED_AT"], os.environ["RECOVERY_URL"])
