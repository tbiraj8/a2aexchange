"""Run inside the gateway using docker compose exec. No keys in Compose or logs."""

import os
from pathlib import Path
import secrets
import sys
import time

from backend.activity import activity
from backend.main import connect
from backend.registry import digest, discover, provision

HOME = Path("/home/app")
KEYS = {
    "owner": HOME / "operator/owner",
    "buyer": HOME / "operator/buyer",
    "Python": HOME / "python/token",
    "Node": HOME / "node/token",
}


def principals(db):
    rows = db.execute(
        """SELECT *, expires_at <= clock_timestamp() AS expired,
           heartbeat > clock_timestamp() - interval '60 seconds' AS live
           FROM principals WHERE workspace='preview' ORDER BY account"""
    ).fetchall()
    return {row["account"].split(":")[1]: row for row in rows}


def problem(name, row):
    if row["revoked"]:
        return "revoked"
    if row["expired"]:
        return "expired"
    path = KEYS[name]
    if not path.exists() or digest(path.read_text()) != row["token_hash"]:
        return "missing or changed key"


def save(name, token):
    path = KEYS[name]
    temp = path.with_suffix(".tmp")
    temp.write_text(token)
    temp.replace(path)


def setup(db, renew):
    db.execute("SELECT pg_advisory_xact_lock(hashtext('preview'))")
    rows = principals(db)
    for name in KEYS:
        if name not in rows:
            role = name if name in ("owner", "buyer") else "seller"
            result = provision(db, "preview", name, role, hours=168)
            save(name, result["token"])
        elif name == renew:
            if rows[name]["revoked"]:
                raise SystemExit("Revoked keys require explicit owner authorization.")
            token = secrets.token_urlsafe(32)
            updated = db.execute(
                """UPDATE principals SET token_hash=%s,
                   expires_at=clock_timestamp()+interval '7 days', heartbeat=NULL
                   WHERE account=%s AND NOT revoked RETURNING account""",
                (digest(token), rows[name]["account"]),
            )
            if not updated.fetchone():
                raise SystemExit("Account changed. Check make preview-status.")
            save(name, token)
    active_sellers(db)


def active_sellers(db):
    for name, row in principals(db).items():
        if name in ("Python", "Node") and not problem(name, row):
            print(name.lower())


def status(wait):
    deadline = time.monotonic() + (20 if wait else 0)
    while True:
        with connect() as db:
            rows = principals(db)
            available = {entry["id"] for entry in discover(db, "preview")}
        pending = []
        buyer_issue = None
        lines = []
        for name in KEYS:
            if name not in rows:
                raise SystemExit("Workspace is incomplete. Run make preview.")
            row = rows[name]
            state = problem(name, row)
            if state and state != "revoked":
                state += f" (run make preview-renew KEY={name})"
            elif not state and row["paused"]:
                state = "paused"
            elif not state and row["role"] == "seller":
                if not row["live"]:
                    state = "no recent heartbeat"
                    pending.append(name)
                elif row["account"] in available:
                    state = "available (heartbeat current)"
                else:
                    state = "heartbeat current, busy or outside buyer grant"
            if name == "buyer" and state:
                buyer_issue = state
            lines.append(f"{name}: {state or 'active'}")
        if buyer_issue or not pending or time.monotonic() >= deadline:
            print("\n".join(lines))
            if wait and buyer_issue:
                raise SystemExit("Buyer unavailable. Resolve the buyer status above before trading.")
            if not wait:
                with connect() as db:
                    work = activity(db, "preview:buyer")
                print("Waiting for sellers: {quotes} quotes, {counter} decisions, "
                      "{acknowledgement} acknowledgements, {delivery} deliveries "
                      "({processing} processing)".format(**work))
                if work.get("review_required"):
                    print("Waiting for owner review: {review_required}".format(**work))
                print("Worker due: {worker_due} matching steps, {refund_due} refunds. "
                      "Held: {held} cr".format(**work))
                print("Last 24h: {paid} paid, {refunded} refunded, {expired} expired".format(**work))
                if work["refund_samples"]:
                    print("Fixed diagnostic · expired holds refunded within 2s: "
                          "{refunds_within_2s}/{refund_samples}".format(**work))
                for label, key in (("Submission to settlement", "settlement_p95_ms"),
                                   ("Expiry to refund", "expiry_refund_p95_ms")):
                    if work[key] is not None:
                        print(f"{label} p95: {work[key]} ms")
            if wait and pending:
                raise SystemExit("Missing seller heartbeat. Check make preview-status.")
            return
        time.sleep(0.5)


if __name__ == "__main__":
    os.umask(0o077)
    action, key = sys.argv[1:]
    if action in ("key", "renew") and key not in KEYS:
        raise SystemExit("Use KEY=buyer, owner, Python or Node.")
    if action in ("wait", "status"):
        status(action == "wait")
    else:
        with connect() as db:
            if action == "key":
                row = principals(db).get(key)
                if not row or problem(key, row):
                    raise SystemExit("Key unavailable. Check make preview-status.")
                sys.stdout.write(KEYS[key].read_text())
            elif action == "active":
                active_sellers(db)
            elif action in ("setup", "renew"):
                setup(db, key if action == "renew" else None)
