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


def lock_workspace_shared(db, workspace):
    db.execute("SELECT pg_advisory_xact_lock_shared(1, hashtext(%s))", (workspace,))


def awards_block_reason(db, workspace):
    # Hold both gates through commit. A workspace may have no controls row yet.
    lock_workspace_shared(db, workspace)
    global_state = db.execute(
        "SELECT awards_paused FROM system_controls WHERE id=1 FOR SHARE"
    ).fetchone()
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
               WHEN rate_limits.window_start >= EXCLUDED.window_start
               THEN rate_limits.count + 1
               ELSE 1
           END,
           window_start = GREATEST(rate_limits.window_start, EXCLUDED.window_start)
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
    # Read accounts, jobs, and transfers in one SQL statement so READ COMMITTED
    # callers never observe a torn snapshot across concurrent reserve/settle commits.
    account_ids = sorted(expected_accounts)
    openings = [expected_accounts[aid] for aid in account_ids]
    buyers = list(buyer_accounts)
    rows = db.execute(
        """WITH expected_accounts(id, opening) AS (
               SELECT * FROM unnest(%s::text[], %s::bigint[])
           ),
           incoming AS (
               SELECT destination AS id, COALESCE(sum(amount), 0) AS total
               FROM transfers WHERE destination = ANY(%s::text[])
               GROUP BY destination
           ),
           outgoing AS (
               SELECT source AS id, COALESCE(sum(amount), 0) AS total
               FROM transfers WHERE source = ANY(%s::text[])
               GROUP BY source
           ),
           account_issues AS (
               SELECT
                   CASE WHEN a.id IS NULL THEN 'missing_account' ELSE 'balance_mismatch' END AS kind,
                   e.id AS account,
                   NULL::text AS job_id,
                   NULL::text AS state,
                   e.opening + COALESCE(i.total, 0) - COALESCE(o.total, 0) AS expected,
                   a.credits AS actual
               FROM expected_accounts e
               LEFT JOIN accounts a ON a.id = e.id
               LEFT JOIN incoming i ON i.id = e.id
               LEFT JOIN outgoing o ON o.id = e.id
               WHERE a.id IS NULL
                  OR a.credits <> (e.opening + COALESCE(i.total, 0) - COALESCE(o.total, 0))
           ),
           ws_jobs AS (
               SELECT id, buyer_account, seller, state, price, reserved
               FROM jobs WHERE buyer_account = ANY(%s::text[])
           ),
           job_tx AS (
               SELECT
                   j.id, j.buyer_account, j.seller, j.state, j.price, j.reserved,
                   count(t.id) AS tx_count,
                   max(CASE WHEN t.phase = 'RESERVE' THEN t.source END) AS r_src,
                   max(CASE WHEN t.phase = 'RESERVE' THEN t.destination END) AS r_dst,
                   max(CASE WHEN t.phase = 'RESERVE' THEN t.amount END) AS r_amt,
                   max(CASE WHEN t.phase = 'SETTLE' THEN t.source END) AS s_src,
                   max(CASE WHEN t.phase = 'SETTLE' THEN t.destination END) AS s_dst,
                   max(CASE WHEN t.phase = 'SETTLE' THEN t.amount END) AS s_amt
               FROM ws_jobs j
               LEFT JOIN transfers t ON t.job_id = j.id
               GROUP BY j.id, j.buyer_account, j.seller, j.state, j.price, j.reserved
           ),
           job_issues AS (
               SELECT
                   CASE
                       WHEN state IN ('OPEN', 'UNMATCHED', 'UNFUNDED', 'CANCELED') THEN 'unexpected_transfer'
                       WHEN state = 'RESERVED' THEN 'reserve_mismatch'
                       ELSE 'settlement_mismatch'
                   END AS kind,
                   NULL::text AS account,
                   id::text AS job_id,
                   state::text AS state,
                   NULL::bigint AS expected,
                   NULL::bigint AS actual
               FROM job_tx
               WHERE (state IN ('OPEN', 'UNMATCHED', 'UNFUNDED', 'CANCELED')
                      AND (tx_count <> 0 OR reserved <> 0))
                  OR (state = 'RESERVED'
                      AND (tx_count <> 1
                           OR r_src IS DISTINCT FROM buyer_account
                           OR r_dst IS DISTINCT FROM ('reserve/' || id::text)
                           OR r_amt IS DISTINCT FROM price
                           OR reserved <> price))
                  OR (state = 'PAID'
                      AND (tx_count <> 2
                           OR r_src IS DISTINCT FROM buyer_account
                           OR r_dst IS DISTINCT FROM ('reserve/' || id::text)
                           OR r_amt IS DISTINCT FROM price
                           OR s_src IS DISTINCT FROM ('reserve/' || id::text)
                           OR s_dst IS DISTINCT FROM seller
                           OR s_amt IS DISTINCT FROM price
                           OR reserved <> 0))
                  OR (state = 'REFUNDED'
                      AND (tx_count <> 2
                           OR r_src IS DISTINCT FROM buyer_account
                           OR r_dst IS DISTINCT FROM ('reserve/' || id::text)
                           OR r_amt IS DISTINCT FROM price
                           OR s_src IS DISTINCT FROM ('reserve/' || id::text)
                           OR s_dst IS DISTINCT FROM buyer_account
                           OR s_amt IS DISTINCT FROM price
                           OR reserved <> 0))
           ),
           counts AS (
               SELECT count(*) AS jobs_checked FROM ws_jobs
           )
           SELECT c.jobs_checked, x.kind, x.account, x.job_id, x.state, x.expected, x.actual
           FROM counts c
           LEFT JOIN (
               SELECT * FROM account_issues
               UNION ALL
               SELECT * FROM job_issues
           ) x ON true
           ORDER BY x.kind, x.account, x.job_id""",
        (account_ids, openings, account_ids, account_ids, buyers),
    ).fetchall()
    jobs_checked = rows[0]["jobs_checked"] if rows else 0
    discrepancies = []
    for row in rows:
        kind = row["kind"]
        if kind is None:
            continue
        if kind == "missing_account":
            discrepancies.append(
                {"kind": kind, "account": row["account"], "expected": row["expected"]}
            )
        elif kind == "balance_mismatch":
            discrepancies.append(
                {
                    "kind": kind,
                    "account": row["account"],
                    "expected": row["expected"],
                    "actual": row["actual"],
                }
            )
        else:
            discrepancies.append({"kind": kind, "job_id": row["job_id"], "state": row["state"]})
    return {
        "ok": not discrepancies,
        "workspace": label,
        "accounts_checked": len(account_ids),
        "jobs_checked": jobs_checked,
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


def check_buyer_reconciliation(db, workspace, buyer, *, reason):
    """Record a blocked attempt in the caller's transaction."""
    report = reconcile_workspace(db, workspace)
    if report["ok"]:
        return True
    record_audit(
        db,
        actor="system",
        workspace=workspace,
        action="reconciliation.blocked",
        target=buyer,
        after={"discrepancy_count": len(report["discrepancies"])},
        reason=reason,
    )
    return False


def daily_spend(db, buyer):
    return db.execute(
        """SELECT COALESCE(sum(price),0) AS spent FROM jobs
           WHERE buyer_account=%s AND state IN ('RESERVED','PAID')
           AND reserved_at>=date_trunc('day',clock_timestamp(),'UTC')""",
        (buyer,),
    ).fetchone()["spent"]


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
    stripped = text.lstrip(" ")
    if text and (text[0] in FORMULA_PREFIXES or (stripped and stripped[0] in FORMULA_PREFIXES)):
        if not _SIGNED_INT_RE.fullmatch(text):
            return "'" + text
    return text


def _as_utc(value):
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def statement(db, workspace, buyer, *, job_id=None, since=None, until=None):
    since = _as_utc(since)
    until = _as_utc(until)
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
    # Replay the full wallet for reconciliation and actual per-transfer balances.
    # The statement applies only selected deltas to the period opening balance.
    wallet = opening = OPENING_BUYER_CREDITS
    selected_delta = 0
    earned = 0
    refunded = 0
    movements = []
    for row in all_rows:
        signed = 0
        if row["source"] == buyer:
            signed -= row["amount"]
        if row["destination"] == buyer:
            signed += row["amount"]
        wallet += signed
        if since is not None and row["at"] < since:
            opening += signed
            continue
        if until is not None and row["at"] > until:
            continue
        if job_id is not None and row["job_id"] != job_id:
            continue
        selected_delta += signed
        if row["phase"] == "SETTLE":
            if row["destination"] == buyer:
                refunded += row["amount"]
            else:
                earned += row["amount"]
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
                "buyer_balance_after": wallet,
                "job_state": row["state"],
            }
        )
    return {
        "workspace": workspace,
        "account": buyer,
        "unit": "simulated_credits",
        "opening_credits": opening,
        "available_credits": balance,
        "held_credits": held,
        "earned_by_sellers_credits": earned,
        "refunded_credits": refunded,
        "closing_credits": opening + selected_delta,
        "wallet_closing_credits": wallet,
        "reconciled": wallet == balance,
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
