"""Local operator provisioning and workspace-scoped machine credentials."""

import argparse
import hashlib
import os
from uuid import uuid4
import re
import secrets

from fastapi import HTTPException

from backend.controls import awards_block_reason, reconcile_workspace, record_audit

SKILL = "invoice.extract.v1"
NAME = r"^[A-Za-z][A-Za-z0-9_-]{0,39}$"


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


ROTATION_HOURS = 24


def rotate_credential(db, workspace, account, role):
    token = secrets.token_urlsafe(32)
    updated = db.execute(
        """UPDATE principals SET token_hash=%s, revoked=false, heartbeat=NULL,
        expires_at=clock_timestamp()+%s*interval '1 hour'
        WHERE workspace=%s AND account=%s AND role=%s""",
        (digest(token), ROTATION_HOURS, workspace, account, role),
    )
    return token if updated.rowcount else None


def provision(db, workspace, name, role, per_job=10, daily=100, capacity=1, skill=SKILL, hours=24):
    if not re.fullmatch(NAME, workspace) or not re.fullmatch(NAME, name):
        raise ValueError("Invalid workspace or agent name")
    account = f"{workspace}:{name}"
    token = secrets.token_urlsafe(32)
    if not db.execute(
        "INSERT INTO accounts VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING id",
        (account, 100 if role == "buyer" else 0),
    ).fetchone():
        raise HTTPException(409, "Account already registered")
    db.execute(
        """INSERT INTO principals
        (account, workspace, role, token_hash, expires_at, per_job, daily, capacity, skill)
        VALUES (%s,%s,%s,%s,clock_timestamp()+%s*interval '1 hour',%s,%s,%s,%s)""",
        (account, workspace, role, digest(token), hours, per_job, daily, capacity, skill),
    )
    return {"account": account, "token": token}


def principal(db, account, role=None):
    row = db.execute(
        """SELECT *, NOT revoked AND expires_at>clock_timestamp() AS valid
        FROM principals WHERE account=%s""",
        (account,),
    ).fetchone()
    if not row or not row["valid"] or (role and row["role"] != role):
        raise HTTPException(403, "Active workspace permission required")
    return row


def seller_health(db, workspace, *, excluded=()):
    """Separate active seller heartbeats from offer eligibility and capacity."""
    return db.execute("""
        SELECT count(*) AS eligible,
               count(*) FILTER (WHERE heartbeat > clock_timestamp()-interval '60 seconds') AS live,
               count(*) FILTER (WHERE capacity > (SELECT count(*) FROM jobs
                   WHERE seller=p.account AND state='RESERVED')) AS free
          FROM principals p WHERE workspace=%s AND role='seller'
          AND NOT paused AND NOT revoked AND expires_at>clock_timestamp()
          AND account <> ALL(%s::text[])
    """, (workspace, list(excluded))).fetchone()


def discover(db, workspace, skill=SKILL):
    return db.execute(
        """SELECT account AS id,skill,quote,eta,capacity FROM principals p
        WHERE workspace=%s AND role='seller'
        AND EXISTS (SELECT 1 FROM principals b WHERE b.workspace=p.workspace AND b.role='buyer'
            AND (b.allowed_sellers IS NULL OR p.account=ANY(b.allowed_sellers))) AND NOT paused AND NOT revoked
        AND expires_at>clock_timestamp() AND skill=%s
        AND heartbeat>clock_timestamp()-interval '60 seconds'
        AND capacity>(SELECT count(*) FROM jobs WHERE seller=p.account AND state='RESERVED')
        ORDER BY account""",
        (workspace, skill),
    ).fetchall()


def award_permission(db, job, seller, price):
    buyer = job["buyer_account"]
    # Take the workspace gate before account locks. Suspension refunds existing
    # holds under the exclusive gate and needs the same buyer account.
    if buyer != "buyer":
        blocked = awards_block_reason(db, buyer.split(":", 1)[0])
        if blocked:
            return blocked
    db.execute("SELECT id FROM accounts WHERE id=%s FOR NO KEY UPDATE", (buyer,))
    if buyer == "buyer":
        return None
    # Job lock first. Serialize grants and seller capacity in stable account order.
    db.execute(
        """SELECT account FROM principals WHERE account IN (%s,%s)
        ORDER BY account FOR UPDATE""",
        (buyer, seller),
    ).fetchall()
    grant = db.execute(
        """SELECT * FROM principals WHERE account=%s AND role='buyer'
        AND NOT paused AND NOT revoked AND expires_at>clock_timestamp()""",
        (buyer,),
    ).fetchone()
    if not grant or price > grant["per_job"]:
        return "Spending grant unavailable"
    reconciliation = reconcile_workspace(db, grant["workspace"])
    if not reconciliation["ok"]:
        record_audit(
            db,
            actor="system",
            workspace=grant["workspace"],
            action="reconciliation.blocked",
            target=buyer,
            after={"discrepancy_count": len(reconciliation["discrepancies"])},
            reason="Accounting discrepancy detected before reservation",
        )
        return "Accounting discrepancy detected"
    if seller not in {row["id"] for row in discover(db, grant["workspace"], job["skill"])}:
        return "Seller unavailable"
    spent = db.execute(
        """SELECT COALESCE(sum(price),0) AS spent FROM jobs
        WHERE buyer_account=%s AND state IN ('RESERVED','PAID')
        AND reserved_at>=date_trunc('day',clock_timestamp(),'UTC')""",
        (buyer,),
    ).fetchone()["spent"]
    if spent + price > grant["daily"]:
        return "Daily spending cap reached"
    return None


def main(argv=None):
    from backend.main import connect, initialize

    parser = argparse.ArgumentParser(description="Provision one sandbox workspace principal")
    parser.add_argument("workspace")
    parser.add_argument("--role", choices=("owner", "operator", "auditor"), default="owner")
    parser.add_argument("--name")
    parser.add_argument(
        "--rotate", action="store_true",
        help="Replace the key for 24 hours, clear revocation and heartbeat, and preserve pauses.",
    )
    args = parser.parse_args(argv)
    if os.getenv("MIGRATE_ON_STARTUP", "1") != "0":
        initialize()
    principal_name = args.name or args.role
    with connect() as db:
        if args.rotate:
            token = rotate_credential(db, args.workspace, f"{args.workspace}:{principal_name}", args.role)
            owner = {"token": token}
            if token is None:
                parser.error("Unknown principal")
        else:
            owner = provision(db, args.workspace, principal_name, args.role, hours=168)
        record_audit(
            db,
            actor=f"cli:uid:{os.geteuid()}",
            workspace=args.workspace,
            action="principal.rotate" if args.rotate else "principal.register",
            target=f"{args.workspace}:{principal_name}",
            after={"role": args.role, "hours": ROTATION_HOURS if args.rotate else 168},
            correlation_id=str(uuid4()),
        )
    print(owner["token"])


if __name__ == "__main__":
    main()
