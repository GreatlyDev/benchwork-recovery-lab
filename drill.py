"""Run a Benchwork backup and recovery drill against two disposable PostgreSQL servers."""

import hashlib
import json
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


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
    for visitor in seats + waiting:
        result = action(server, "status", visitor)
        if visitor in seats:
            registration = {"status": "confirmed", "position": None}
        else:
            registration = {"status": "waitlisted", "position": waiting.index(visitor) + 1}
        require_equal(result, {"capacity": 3, "confirmed": len(seats), "waiting": len(waiting),
                               "registration": registration}, visitor)


def snapshot(server):
    # Comparing the persisted rows also checks seat order, queue IDs and exact expirations.
    return sql(server, """
        SET TIME ZONE 'UTC';
        SELECT queue_id, token_hash, expires_at FROM workshop_private.registrations ORDER BY queue_id;
    """)


def main():
    artifacts = ROOT / "artifacts"
    artifacts.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="drill-", dir=artifacts))
    archive = run / "benchwork.dump"
    checksum = run / "benchwork.dump.sha256"

    with fresh_server() as source:
        for filename in ["001_workshop.sql", "seed.sql"]:
            sql(source, (ROOT / "sql" / filename).read_text(encoding="utf-8"))
        verify_places(source, SEATS, WAITLIST)
        before = snapshot(source)
        require_equal([row.split("|")[1] for row in before.splitlines()],
                      [hashlib.sha256(name.encode()).hexdigest() for name in SEATS + WAITLIST],
                      "source queue order")
        archive.write_bytes(docker("exec", source, "pg_dump", "-Fc", "-U", "postgres", "benchwork"))
        checksum.write_text(hashlib.sha256(archive.read_bytes()).hexdigest() + "\n", encoding="ascii")

    started = time.monotonic()
    saved = archive.read_bytes()
    digest = hashlib.sha256(saved).hexdigest()
    require_equal(digest, checksum.read_text(encoding="ascii").strip(), "archive SHA-256")
    with fresh_server() as recovered:
        docker("exec", "-i", recovered, "pg_restore", "--exit-on-error", "--single-transaction",
               "--no-owner", "-U", "postgres", "-d", "benchwork", data=saved)
        require_equal(snapshot(recovered), before, "restored rows in queue order")
        verify_places(recovered, SEATS, WAITLIST)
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
    (run / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"PASS | Restored seats: {', '.join(SEATS)} | Waitlist: {', '.join(WAITLIST)}")
    print("Canceling second promoted fourth. New visitor seventh stayed behind fifth and sixth.")
    print(f"Verified restore: {verified_seconds}s | Archive: {len(saved)} bytes | Report: {run / 'report.json'}")


if __name__ == "__main__":
    main()
