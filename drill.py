"""Run a Benchwork backup and recovery drill against two disposable PostgreSQL servers."""

import argparse
import base64
import hashlib
import json
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parent
IMAGE = "postgres:17-alpine"
SEATS = ["first", "second", "third"]
WAITLIST = ["fourth", "fifth", "sixth"]


def docker(*args, data=None):
    return subprocess.run(["docker", *args], input=data, stdout=subprocess.PIPE,
                          check=True).stdout


@contextmanager
def fresh_server():
    container = docker("run", "--detach", "--rm", "--network", "none",
                       "--tmpfs", "/var/lib/postgresql/data",
                       "--env", "POSTGRES_HOST_AUTH_METHOD=trust", IMAGE).decode().strip()
    try:
        # PID 1 becomes postgres after the entrypoint finishes its temporary init server.
        deadline = time.monotonic() + 90
        while docker("exec", container, "cat", "/proc/1/comm").strip() != b"postgres":
            if time.monotonic() >= deadline:
                raise RuntimeError("PostgreSQL initialization timed out")
            time.sleep(0.25)
        while subprocess.run(["docker", "exec", container, "pg_isready", "-q", "-U", "postgres"]).returncode:
            if time.monotonic() >= deadline:
                raise RuntimeError("PostgreSQL did not accept connections")
            time.sleep(0.25)
        docker("exec", container, "createdb", "-U", "postgres", "benchwork")
        yield container
    finally:
        docker("rm", "--force", "--volumes", container)


def sql(server, query):
    return docker("exec", "-i", server, "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
                  "-U", "postgres", "-d", "benchwork", data=query.encode()).decode().strip()


def require_equal(actual, expected, label):
    if actual != expected:
        raise RuntimeError(f"{label}: expected {expected!r}, got {actual!r}")


def action(server, operation, visitor):
    digest = hashlib.sha256(visitor.encode()).hexdigest()
    result = sql(server, f"SELECT public.workshop_action('{operation}', '{digest}');")
    return json.loads(result)


def verify_places(server, seats, waiting):
    statuses = {visitor: action(server, "status", visitor) for visitor in seats + waiting}
    verify_statuses(statuses, seats, waiting)


def verify_statuses(statuses, seats, waiting):
    for visitor, result in statuses.items():
        if visitor in seats:
            registration = {"status": "confirmed", "position": None}
        elif visitor in waiting:
            registration = {"status": "waitlisted", "position": waiting.index(visitor) + 1}
        else:
            registration = None
        require_equal(result, {"capacity": 3, "confirmed": len(seats), "waiting": len(waiting),
                               "registration": registration}, visitor)


def snapshot(server):
    # Comparing the persisted rows also checks seat order, queue IDs and exact expirations.
    return sql(server, """
        SET TIME ZONE 'UTC';
        SELECT queue_id, token_hash, expires_at FROM workshop_private.registrations ORDER BY queue_id;
    """)


def aws(*args):
    result = subprocess.run(["aws", *args, "--output", "json", "--no-cli-pager"],
                            stdout=subprocess.PIPE, check=True)
    return json.loads(result.stdout)


def upload_backup(bucket, archive, sha256):
    owner = aws("sts", "get-caller-identity")["Account"]
    target = ["--bucket", bucket, "--expected-bucket-owner", owner]
    public_block = aws("s3api", "get-public-access-block", *target)["PublicAccessBlockConfiguration"]
    required = ["BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"]
    if not all(public_block.get(setting) is True for setting in required):
        raise RuntimeError("The backup bucket must enable all four S3 Block Public Access settings")
    require_equal(aws("s3api", "get-bucket-versioning", *target).get("Status"), "Enabled", "S3 versioning")
    key = f"drills/{uuid4()}/benchwork.dump"
    checksum = base64.b64encode(bytes.fromhex(sha256)).decode("ascii")
    result = aws("s3api", "put-object", *target, "--key", key, "--body", str(archive),
                 "--server-side-encryption", "AES256", "--checksum-algorithm", "SHA256",
                 "--checksum-sha256", checksum, "--if-none-match", "*")
    require_equal(result.get("ChecksumSHA256"), checksum, "S3 upload checksum")
    version = result.get("VersionId")
    if not version or version == "null":
        raise RuntimeError("S3 did not return a version ID for the backup")
    return {"bucket": bucket, "key": key, "version_id": version, "owner": owner}


def download_backup(backup, destination):
    result = aws("s3api", "get-object", "--bucket", backup["bucket"], "--key", backup["key"],
                 "--version-id", backup["version_id"], "--expected-bucket-owner", backup["owner"],
                 "--checksum-mode", "ENABLED", str(destination))
    require_equal(result.get("VersionId"), backup["version_id"], "downloaded S3 version")
    return result


def restore_dump(server, saved, database="benchwork"):
    docker("exec", "-i", server, "pg_restore", "--exit-on-error", "--single-transaction",
           "--no-owner", "-U", "postgres", "-d", database, data=saved)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--s3-bucket", help="Back up to this versioned private bucket and restore from S3")
    parser.add_argument("--alert-test", choices=["none", "restore-target", "waitlist-order"], default="none",
                        help="Introduce a failure on the disposable restore target to test issue alerts")
    args = parser.parse_args()
    artifacts = ROOT / "artifacts"
    artifacts.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="drill-", dir=artifacts))
    archive = run / "benchwork.dump"
    checksum = run / "benchwork.dump.sha256"
    backup = None

    with fresh_server() as source:
        for filename in ["001_workshop.sql", "seed.sql"]:
            sql(source, (ROOT / "sql" / filename).read_text(encoding="utf-8"))
        verify_places(source, SEATS, WAITLIST)
        before = snapshot(source)
        require_equal([row.split("|")[1] for row in before.splitlines()],
                      [hashlib.sha256(name.encode()).hexdigest() for name in SEATS + WAITLIST],
                      "source queue order")
        archive.write_bytes(docker("exec", source, "pg_dump", "-Fc", "-U", "postgres", "benchwork"))
        source_digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        checksum.write_text(source_digest + "\n", encoding="ascii")
        if args.s3_bucket:
            backup = upload_backup(args.s3_bucket, archive, source_digest)
            archive.unlink()

    started = time.monotonic()
    if backup:
        archive = run / "restored-from-s3.dump"
        download_backup(backup, archive)
    saved = archive.read_bytes()
    digest = hashlib.sha256(saved).hexdigest()
    require_equal(digest, checksum.read_text(encoding="ascii").strip(), "archive SHA-256")
    with fresh_server() as recovered:
        database = "missing_alert_test_db" if args.alert_test == "restore-target" else "benchwork"
        restore_dump(recovered, saved, database)
        if args.alert_test == "waitlist-order":
            # Rejoin at the end: the counts stay correct but the FIFO order changes.
            action(recovered, "cancel", "fourth")
            action(recovered, "reserve", "fourth")
        verify_places(recovered, SEATS, WAITLIST)
        require_equal(snapshot(recovered), before, "restored rows in queue order")
        verified_seconds = round(time.monotonic() - started, 2)
        require_equal(action(recovered, "status", "withdrawn")["registration"], None, "withdrawn visitor")
        require_equal(action(recovered, "reserve", "seventh")["registration"],
                      {"status": "waitlisted", "position": 4}, "new arrival after restore")
        action(recovered, "cancel", "second")
        verify_places(recovered, ["first", "third", "fourth"], ["fifth", "sixth", "seventh"])

    report = {"confirmed_in_order": SEATS, "waitlist_in_order": WAITLIST,
              "canceled_after_restore": "second", "promoted": "fourth",
              "remaining_waitlist": ["fifth", "sixth", "seventh"],
              "archive_bytes": len(saved), "archive_sha256": digest,
              "seconds_to_verified_restore": verified_seconds}
    if backup:
        report["s3"] = {key: backup[key] for key in ("bucket", "key", "version_id")}
    (run / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"PASS | Restored seats: {', '.join(SEATS)} | Waitlist: {', '.join(WAITLIST)}")
    print("Canceling second promoted fourth. New visitor seventh stayed behind fifth and sixth.")
    print(f"Verified restore: {verified_seconds}s | Archive: {len(saved)} bytes | Report: {run / 'report.json'}")


if __name__ == "__main__":
    main()
