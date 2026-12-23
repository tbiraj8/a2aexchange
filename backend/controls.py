"""Audit logging, safety controls, accounting reconciliation, rate limits, and statements."""

import csv
import io
import os
import re
from datetime import datetime, timezone

from fastapi import HTTPException
from psycopg.types.json import Jsonb

OPENING_BUYER_CREDITS = 100
DEFAULT_RATE_LIMIT_PER_MINUTE = 600
REDACTED_KEYS = frozenset(
    {
        "token",
        "token_hash",
        "authorization",
        "password",
        "secret",
        "api_key",
        "document",
        "raw_document",
        "payload",
        "review_document",
        "review_reason",
    }
)
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_SIGNED_INT_RE = re.compile(r"^-\d+$")


def redact(value):
    if isinstance(value, dict):
        return {
            k: ("[redacted]" if str(k).lower() in REDACTED_KEYS else redact(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def record_audit(
    db,
    *,
    actor,
    action,
    workspace=None,
    target=None,
    before=None,
    after=None,
    reason=None,
    correlation_id=None,
):
    safe_before = redact(before) if before is not None else None
    safe_after = redact(after) if after is not None else None
    db.execute(
        """INSERT INTO audit_events
           (actor, workspace, action, target, before_state, after_state, reason, correlation_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (
            actor,
            workspace,
            action,
            target,
            Jsonb(safe_before) if safe_before is not None else None,
            Jsonb(safe_after) if safe_after is not None else None,
            reason,
            correlation_id,
        ),
    )


def system_status(db):
    row = db.execute(
        "SELECT awards_paused, paused_reason, updated_by, updated_at FROM system_controls WHERE id=1"
    ).fetchone()
    if not row:
        return {"awards_paused": False, "paused_reason": None, "updated_by": None, "updated_at": None}
    return row


def workspace_status(db, workspace):
    row = db.execute(
        """SELECT workspace, suspended, reason, updated_by, updated_at
           FROM workspace_controls WHERE workspace=%s""",
        (workspace,),
    ).fetchone()
    if not row:
        return {
            "workspace": workspace,
            "suspended": False,
            "reason": None,
            "updated_by": None,
            "updated_at": None,
        }
    return row


def awards_block_reason(db, workspace):
    global_state = system_status(db)
    if global_state["awards_paused"]:
        return "New awards paused by operator"
    ws_state = workspace_status(db, workspace)
    if ws_state["suspended"]:
        return "Workspace suspended by operator"
    return None


def _rate_limit_per_minute():
    raw = os.getenv("AGENT_RATE_LIMIT_PER_MINUTE", "").strip()
    if not raw:
        return DEFAULT_RATE_LIMIT_PER_MINUTE
    try:
        parsed = int(raw)
    except ValueError:
        return DEFAULT_RATE_LIMIT_PER_MINUTE
    return parsed if parsed > 0 else DEFAULT_RATE_LIMIT_PER_MINUTE


def enforce_rate_limit(db, account, bucket="api"):
    limit = _rate_limit_per_minute()
    now = db.execute("SELECT clock_timestamp() AS t").fetchone()["t"]
    window_start = now.replace(second=0, microsecond=0)
    count = db.execute(
        """INSERT INTO rate_limits (account, bucket, window_start, count)
           VALUES (%s, %s, %s, 1)
           ON CONFLICT (account, bucket) DO UPDATE
           SET count = CASE
               WHEN rate_limits.window_start = EXCLUDED.window_start
               THEN rate_limits.count + 1
               ELSE 1
           END,
           window_start = EXCLUDED.window_start
           RETURNING count""",
        (account, bucket, window_start),
    ).fetchone()["count"]
    # Commit immediately so rate-limit hits survive later read-only rollbacks or 429s.
    db.commit()
    if count > limit:
        retry_after = max(1, 60 - now.second)
        raise HTTPException(
            429,
            "Rate limit exceeded. Retry shortly.",
            headers={"Retry-After": str(retry_after)},
        )


def _check_accounts_and_jobs(db, label, expected_accounts, buyer_accounts):
    discrepancies = []
    account_ids = sorted(expected_accounts)
    if account_ids:
        actual_rows = {
            row["id"]: row["credits"]
            for row in db.execute(
                "SELECT id, credits FROM accounts WHERE id = ANY(%s)", (account_ids,)
            ).fetchall()
        }
        incoming = {
            row["id"]: row["total"]
            for row in db.execute(
                """SELECT destination AS id, COALESCE(sum(amount), 0) AS total
                   FROM transfers WHERE destination = ANY(%s) GROUP BY destination""",
                (account_ids,),
            ).fetchall()
        }
        outgoing = {
            row["id"]: row["total"]
            for row in db.execute(
                """SELECT source AS id, COALESCE(sum(amount), 0) AS total
                   FROM transfers WHERE source = ANY(%s) GROUP BY source""",
                (account_ids,),
            ).fetchall()
        }
        for aid in account_ids:
            if aid not in actual_rows:
                discrepancies.append(
                    {"kind": "missing_account", "account": aid, "expected": expected_accounts[aid]}
                )
                continue
            expected_balance = expected_accounts[aid] + incoming.get(aid, 0) - outgoing.get(aid, 0)
            actual_balance = actual_rows[aid]
            if actual_balance != expected_balance:
                discrepancies.append(
                    {
                        "kind": "balance_mismatch",
                        "account": aid,
                        "expected": expected_balance,
                        "actual": actual_balance,
                    }
                )

    jobs = []
    if buyer_accounts:
        jobs = db.execute(
            """SELECT id, buyer_account, seller, state, price, reserved
               FROM jobs WHERE buyer_account = ANY(%s) ORDER BY id""",
            (list(buyer_accounts),),
        ).fetchall()
        transfers_by_job = {}
        if jobs:
            job_ids = [j["id"] for j in jobs]
            for row in db.execute(
                """SELECT job_id, phase, source, destination, amount
                   FROM transfers WHERE job_id = ANY(%s) ORDER BY id""",
                (job_ids,),
            ).fetchall():
                transfers_by_job.setdefault(row["job_id"], []).append(row)
        for job in jobs:
            txs = {t["phase"]: t for t in transfers_by_job.get(job["id"], [])}
            reserve_id = f"reserve/{job['id']}"
            state = job["state"]
            price = job["price"]
            reserved = job["reserved"]
            jid = str(job["id"])
            if state in ("OPEN", "UNMATCHED", "UNFUNDED", "CANCELED"):
                if txs or reserved != 0:
                    discrepancies.append({"kind": "unexpected_transfer", "job_id": jid, "state": state})
            elif state == "RESERVED":
                r = txs.get("RESERVE")
                if (
                    not r
                    or "SETTLE" in txs
                    or r["source"] != job["buyer_account"]
                    or r["destination"] != reserve_id
                    or r["amount"] != price
                    or reserved != price
                ):
                    discrepancies.append({"kind": "reserve_mismatch", "job_id": jid, "state": state})
            elif state in ("PAID", "REFUNDED"):
                r = txs.get("RESERVE")
                s = txs.get("SETTLE")
                expected_dest = job["seller"] if state == "PAID" else job["buyer_account"]
                if (
                    not r
                    or not s
                    or r["source"] != job["buyer_account"]
                    or r["destination"] != reserve_id
                    or r["amount"] != price
                    or s["source"] != reserve_id
                    or s["destination"] != expected_dest
                    or s["amount"] != price
                    or reserved != 0
                ):
                    discrepancies.append({"kind": "settlement_mismatch", "job_id": jid, "state": state})

    return {
        "ok": not discrepancies,
        "workspace": label,
        "accounts_checked": len(account_ids),
        "jobs_checked": len(jobs),
        "discrepancies": discrepancies,
    }


def reconcile_workspace(db, workspace):
    principals = db.execute(
        "SELECT account, role FROM principals WHERE workspace=%s AND role IN ('buyer', 'seller')",
        (workspace,),
    ).fetchall()
    expected_accounts = {
        row["account"]: (OPENING_BUYER_CREDITS if row["role"] == "buyer" else 0)
        for row in principals
    }
    buyers = [row["account"] for row in principals if row["role"] == "buyer"]
    return _check_accounts_and_jobs(db, workspace, expected_accounts, buyers)


def reconcile_all(db):
    workspaces = [
        row["workspace"]
        for row in db.execute(
            "SELECT DISTINCT workspace FROM principals ORDER BY workspace"
        ).fetchall()
    ]
    reports = [
        _check_accounts_and_jobs(
            db,
            "local-demo",
            {"buyer": OPENING_BUYER_CREDITS, "S01": 0, "S02": 0, "S03": 0},
            ["buyer"],
        )
    ]
    for ws in workspaces:
        reports.append(reconcile_workspace(db, ws))
    return {
        "ok": all(r["ok"] for r in reports),
        "workspaces": reports,
    }


def _csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    text = value.isoformat() if isinstance(value, datetime) else str(value)
    if text and text[0] in FORMULA_PREFIXES and not _SIGNED_INT_RE.fullmatch(text):
        return "'" + text
    return text


def statement(db, workspace, buyer, *, job_id=None, since=None, until=None):
    balance = db.execute("SELECT credits FROM accounts WHERE id=%s", (buyer,)).fetchone()["credits"]
    held = db.execute(
        "SELECT COALESCE(sum(reserved), 0) AS held FROM jobs WHERE buyer_account=%s",
        (buyer,),
    ).fetchone()["held"]
    all_rows = db.execute(
        """SELECT t.id, t.job_id, t.at, t.phase, t.source, t.destination, t.amount, j.state
           FROM transfers t JOIN jobs j ON j.id=t.job_id
           WHERE j.buyer_account=%s ORDER BY t.id ASC""",
        (buyer,),
    ).fetchall()
    running = OPENING_BUYER_CREDITS
    earned = 0
    refunded = 0
    movements = []
    for row in all_rows:
        signed = 0
        if row["source"] == buyer:
            signed -= row["amount"]
        if row["destination"] == buyer:
            signed += row["amount"]
        if row["phase"] == "SETTLE":
            if row["destination"] == buyer:
                refunded += row["amount"]
            else:
                earned += row["amount"]
        running += signed
        if job_id is not None and row["job_id"] != job_id:
            continue
        if since is not None and row["at"] < since:
            continue
        if until is not None and row["at"] > until:
            continue
        movements.append(
            {
                "id": row["id"],
                "job_id": str(row["job_id"]),
                "at": row["at"],
                "phase": row["phase"],
                "source": row["source"],
                "destination": row["destination"],
                "amount": row["amount"],
                "signed_buyer_delta": signed,
                "buyer_balance_after": running,
                "job_state": row["state"],
            }
        )
    return {
        "workspace": workspace,
        "account": buyer,
        "unit": "simulated_credits",
        "opening_credits": OPENING_BUYER_CREDITS,
        "available_credits": balance,
        "held_credits": held,
        "earned_by_sellers_credits": earned,
        "refunded_credits": refunded,
        "closing_credits": running,
        "reconciled": running == balance,
        "generated_at": datetime.now(timezone.utc),
        "movements": movements,
    }


def statement_csv(data):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "transfer_id",
            "job_id",
            "at_utc",
            "phase",
            "source",
            "destination",
            "amount",
            "signed_buyer_delta",
            "buyer_balance_after",
            "job_state",
            "unit",
        ]
    )
    for row in data["movements"]:
        writer.writerow(
            [
                _csv_cell(row["id"]),
                _csv_cell(row["job_id"]),
                _csv_cell(row["at"]),
                _csv_cell(row["phase"]),
                _csv_cell(row["source"]),
                _csv_cell(row["destination"]),
                _csv_cell(row["amount"]),
                _csv_cell(row["signed_buyer_delta"]),
                _csv_cell(row["buyer_balance_after"]),
                _csv_cell(row["job_state"]),
                _csv_cell(data["unit"]),
            ]
        )
    return buffer.getvalue()
