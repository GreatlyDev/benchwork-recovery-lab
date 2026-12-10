"""Restore a retained Benchwork S3 version using its original private drill report."""

import argparse
import base64
import hashlib
import json
import re
import tempfile
from pathlib import Path

from drill import (SEATS, WAITLIST, action, aws, download_backup, fresh_server,
                   require_equal, restore_dump, snapshot, sql, verify_statuses)


def read_receipt(path, expected_sha256=None):
    receipt = json.loads(path.read_text(encoding="utf-8-sig"))
    target = receipt.get("s3") if isinstance(receipt, dict) else None
    if not isinstance(target, dict) or not all(isinstance(target.get(field), str) and target[field].strip()
                                               for field in ("bucket", "key", "version_id")):
        raise ValueError("Supply the original drill report with its bucket, key and S3 version ID")
    if target["version_id"] == "null":
        raise ValueError("An unversioned backup has no retained S3 version ID")
    digest = receipt.get("archive_sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("The original report must contain the archive's SHA-256")
    if expected_sha256 is not None:
        require_equal(digest, expected_sha256, "selected receipt SHA-256")
    return target, digest


def verify_restored_queue(server):
    names = SEATS + WAITLIST
    visitors = {hashlib.sha256(name.encode()).hexdigest(): name for name in names}
    rows = [row.split("|") for row in snapshot(server).splitlines()]
    # The fixture cancels queue ID 3 before the original backup.
    queue_ids = [int(row[0]) for row in rows]
    require_equal(queue_ids, [1, 2, 4, 5, 6, 7], "archived queue IDs")
    require_equal([visitors.get(row[1]) for row in rows], names, "archived visitors in queue order")
    active_sql = """SELECT token_hash FROM workshop_private.registrations
                    WHERE expires_at > statement_timestamp() ORDER BY queue_id;"""
    # A reservation can expire between status calls. Compare a stable view.
    for _ in range(len(names) + 1):
        before = sql(server, active_sql)
        statuses = {name: action(server, "status", name) for name in names}
        if before == sql(server, active_sql):
            active = [visitors[token] for token in before.splitlines()]
            verify_statuses(statuses, active[:3], active[3:])
            return {"archived_confirmed": SEATS, "archived_waitlist": WAITLIST,
                    "queue_ids": queue_ids,
                    "active_confirmed": active[:3], "active_waitlist": active[3:],
                    "expired_visitors": [name for name in names if name not in active]}
    raise RuntimeError("Active registrations kept changing during verification")


def replay(receipt, expected_sha256=None):
    target, expected_digest = read_receipt(receipt, expected_sha256)
    owner = aws("sts", "get-caller-identity")["Account"]
    with tempfile.TemporaryDirectory(prefix="benchwork-replay-") as directory:
        archive = Path(directory) / "benchwork.dump"
        metadata = download_backup({**target, "owner": owner}, archive)
        saved = archive.read_bytes()
    digest = hashlib.sha256(saved).digest()
    require_equal(digest.hex(), expected_digest, "archive SHA-256 from original report")
    require_equal(metadata.get("ChecksumSHA256"), base64.b64encode(digest).decode("ascii"), "S3 SHA-256")
    with fresh_server() as recovered:
        restore_dump(recovered, saved)
        queue = verify_restored_queue(recovered)
    return {"backup_last_modified": metadata["LastModified"], "archive_bytes": len(saved),
            "archive_sha256": digest.hex(), **queue}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path, required=True, help="Original private S3 drill report")
    parser.add_argument("--expected-sha256", help="Require this exact backup before contacting AWS")
    args = parser.parse_args()
    print(json.dumps(replay(args.receipt, args.expected_sha256), indent=2))
