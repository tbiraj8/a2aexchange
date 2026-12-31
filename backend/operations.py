"""Dashboard read models. Never serialize raw prompts, checks or principals."""

from fastapi import HTTPException

from backend.activity import STAGE_SQL, activity
from backend.controls import reconcile_workspace, system_status, workspace_status
from backend.registry import principal
from backend.routing import SELLER_SAMPLE_SQL


def snapshot_principal(db, account, role=None):
    # All dashboard panels must describe a single committed snapshot.
    db.rollback()
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    return principal(db, account, role)


def reader(db, account):
    actor = snapshot_principal(db, account)
    if actor["role"] not in ("buyer", "owner", "auditor"):
        raise HTTPException(403, "Buyer, owner or auditor required")
    buyer = db.execute(
        """SELECT account, per_job, daily, ack_ms, refund_ms, target_pct
           FROM principals WHERE workspace=%s AND role='buyer'
             AND (%s OR account=%s)""",
        (actor["workspace"], actor["role"] in ("owner", "auditor"), account),
    ).fetchone()
    if not buyer:
        raise HTTPException(409, "Register a buyer first")
    return actor, buyer


def performance(db, workspace, buyer):
    return db.execute(
        f"""WITH samples AS (
            SELECT j.seller, j.state, j.reason,
                   ceil(extract(epoch FROM coalesce(d.replied_at,t.at)-j.reserved_at)*1000) AS ms
            FROM jobs j JOIN transfers t ON t.job_id=j.id AND t.phase='SETTLE'
            LEFT JOIN prompts d ON d.job_id=j.id AND d.kind='input' AND d.recipient=j.seller
            WHERE j.buyer_account=%s AND t.at >= now()-interval '24 hours'
              AND {SELLER_SAMPLE_SQL}
        ), scores AS (
            SELECT seller, count(*) AS settled, count(*) FILTER (WHERE state='PAID') AS paid,
                   count(*) FILTER (WHERE state='REFUNDED') AS refunds,
                   count(*) FILTER (WHERE reason='Delivery expired') AS timeouts,
                   percentile_disc(0.5) WITHIN GROUP (ORDER BY ms) AS p50,
                   percentile_disc(0.95) WITHIN GROUP (ORDER BY ms) AS p95
            FROM samples GROUP BY seller
        )
        SELECT p.account,p.role,p.capacity,p.heartbeat,p.quote,p.eta,
               CASE WHEN p.revoked THEN 'Revoked' WHEN p.expires_at<=now() THEN 'Expired'
                    WHEN p.paused THEN 'Paused' WHEN p.role='buyer' THEN 'Active'
                    WHEN p.heartbeat>now()-interval '60 seconds' THEN 'Online'
                    ELSE 'Offline' END AS status,
               coalesce(s.settled,0) AS settled,coalesce(s.paid,0) AS paid,
               coalesce(s.refunds,0) AS refunds,coalesce(s.timeouts,0) AS timeouts,s.p50,s.p95
        FROM principals p LEFT JOIN scores s ON s.seller=p.account
        WHERE p.workspace=%s AND p.role IN ('buyer','seller') ORDER BY p.role,p.account""",
        (buyer, workspace),
    ).fetchall()


def reliability(db, buyer):
    # Include outstanding misses. A late response remains a miss after recovery.
    # Old jobs without recorded targets are excluded.
    rows = db.execute(
        """WITH samples AS (
          SELECT j.id,j.seller,j.target_pct,x.metric,x.started,x.finished,x.limit_ms,
                 j.reason,t.at AS settled_at,
                 x.started+x.limit_ms*interval '1 millisecond' AS due
          FROM jobs j JOIN prompts a ON a.job_id=j.id AND a.kind='award'
          LEFT JOIN transfers t ON j.id=t.job_id AND t.phase='SETTLE'
          CROSS JOIN LATERAL (VALUES
            ('ack',a.sent_at,a.replied_at,j.ack_ms),
            ('refund',j.deadline_at,t.at,j.refund_ms)
          ) x(metric,started,finished,limit_ms)
          WHERE j.buyer_account=%s AND j.target_pct IS NOT NULL
            AND (x.metric='ack' OR j.reason='Delivery expired'
                 OR (j.state='RESERVED' AND j.review_until IS NULL AND j.deadline_at<=now()))
        ), measured AS (
          SELECT *,coalesce(finished<=due,false) AS met FROM samples
          WHERE due<=now() AND due>=now()-interval '24 hours'
            -- A suspension closes outstanding prompts. Keep replies and already-due misses.
            AND NOT (metric='ack' AND finished IS NULL
                     AND reason IS NOT DISTINCT FROM 'Workspace suspended by operator'
                     AND settled_at < due)
        ), ranked AS (
          SELECT *,count(*) OVER (PARTITION BY metric,limit_ms,target_pct) AS total,
                 count(*) FILTER (WHERE met) OVER (PARTITION BY metric,limit_ms,target_pct) AS within,
                 row_number() OVER (PARTITION BY metric,limit_ms,target_pct,met ORDER BY due DESC,id) AS n
          FROM measured
        )
        SELECT metric,limit_ms,target_pct,total,within,met,id,seller,due,
               ceil(extract(epoch FROM finished-started)*1000) AS elapsed_ms
        FROM ranked WHERE (met AND n=1) OR (NOT met AND n<=50) ORDER BY due DESC""",
        (buyer,),
    ).fetchall()
    groups = {}
    violations = []
    for row in rows:
        key = row["metric"], row["limit_ms"], row["target_pct"]
        groups[key] = {k: row[k] for k in ("metric", "limit_ms", "target_pct", "total", "within")}
        if not row["met"]:
            violations.append(row)
    return dict(groups=list(groups.values()), violations=violations[:50])


def overview(db, account):
    actor, grant = reader(db, account)
    buyer = grant["account"]
    jobs = db.execute(
        f"""SELECT * FROM (
          (SELECT j.id,j.state,j.created_at,j.deadline_at,j.next_action,j.seller,j.price,
                  {STAGE_SQL} AS stage FROM jobs j
           WHERE j.buyer_account=%s AND j.state IN ('OPEN','RESERVED')
           ORDER BY j.next_action NULLS LAST,j.created_at DESC,j.id DESC LIMIT 100)
          UNION ALL
          (SELECT id,state,created_at,deadline_at,next_action,seller,price,'closed'
           FROM jobs WHERE buyer_account=%s AND state NOT IN ('OPEN','RESERVED')
           ORDER BY created_at DESC,id DESC LIMIT 100)
        ) jobs ORDER BY next_action NULLS LAST,created_at DESC""",
        (buyer, buyer),
    ).fetchall()
    global_state = system_status(db)
    ws_state = workspace_status(db, actor["workspace"])
    controls = {
        "awards_paused": global_state["awards_paused"],
        "paused_reason": global_state["paused_reason"],
        "workspace_suspended": ws_state["suspended"],
        "suspended_reason": ws_state["reason"],
    }
    summary = dict(role=actor["role"], activity=activity(db, buyer), jobs=jobs, controls=controls)
    if actor["role"] == "buyer":
        summary["grant"] = {k: grant[k] for k in ("account", "per_job", "daily")}
        return summary

    transfers = db.execute(
        """SELECT t.id,t.job_id,t.at,t.phase,t.source,t.destination,t.amount
           FROM transfers t JOIN jobs j ON j.id=t.job_id WHERE j.buyer_account=%s
           ORDER BY t.id DESC LIMIT 100""", (buyer,)
    ).fetchall()
    reconciliation = reconcile_workspace(db, actor["workspace"])
    return dict(
        **summary,
        grant=grant,
        agents=performance(db, actor["workspace"], buyer),
        reliability=reliability(db, buyer),
        transfers=transfers,
        reconciliation={
            "ok": reconciliation["ok"],
            "discrepancy_count": len(reconciliation["discrepancies"]),
        },
    )


def timeline(db, account, job_id):
    actor, grant = reader(db, account)
    job = db.execute(
        """SELECT id,state,reason,price,seller,budget,deadline_seconds,bids,processing_at,routing,review_until
           FROM jobs WHERE id=%s AND buyer_account=%s AND transport='inbox'""",
        (job_id, grant["account"]),
    ).fetchone()
    if not job:
        raise HTTPException(404, "Unknown job")
    if actor["role"] == "buyer":
        # Free-text events can disclose other bids and counter decisions.
        del job["bids"]
        job["events"] = db.execute(
            """SELECT id,at,phase || ' · ' || amount || ' cr' AS message
               FROM transfers WHERE job_id=%s ORDER BY id""", (job_id,)
        ).fetchall()
        return job

    if actor["role"] == "owner" and job["state"] == "RESERVED" and job["review_until"]:
        row = db.execute(
            """SELECT i.document,j.delivery FROM jobs j JOIN invoices i ON i.id=j.invoice_id
               WHERE j.id=%s""", (job_id,)
        ).fetchone()
        job["review"] = dict(document=row["document"],
                             fields={c["field"]: c["actual"] for c in row["delivery"]})
    job["bids"] = [
        {k: bid.get(k) for k in ("id", "quote", "eta", "counter", "reason")}
        for bid in sorted(job["bids"], key=lambda bid: (bid["quote"], bid["id"]))
    ]
    job["events"] = db.execute(
        "SELECT id,at,message FROM events WHERE job_id=%s ORDER BY id", (job_id,)
    ).fetchall()
    return job


def list_jobs(db, account, *, limit=50, before_id=None, state=None, seller=None, q=None):
    _, grant = reader(db, account)
    buyer = grant["account"]
    clauses = ["j.buyer_account=%s", "j.transport='inbox'"]
    params = [buyer]
    if before_id is not None:
        cursor = db.execute(
            "SELECT created_at, id FROM jobs WHERE id=%s AND buyer_account=%s AND transport='inbox'",
            (before_id, buyer),
        ).fetchone()
        if not cursor:
            raise HTTPException(404, "Unknown cursor job")
        clauses.append("(j.created_at, j.id) < (%s, %s)")
        params.extend([cursor["created_at"], cursor["id"]])
    if state:
        clauses.append("j.state=%s")
        params.append(state)
    if seller:
        clauses.append("j.seller=%s")
        params.append(seller)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        clauses.append(
            "(j.id::text ILIKE %s ESCAPE '\\' OR COALESCE(j.seller,'') ILIKE %s ESCAPE '\\' "
            "OR j.state::text ILIKE %s ESCAPE '\\')"
        )
        params.extend([pattern, pattern, pattern])
    params.append(limit)
    rows = db.execute(
        f"""SELECT j.id,j.state,j.created_at,j.deadline_at,j.next_action,j.seller,j.price,
                   {STAGE_SQL} AS stage
            FROM jobs j WHERE {' AND '.join(clauses)}
            ORDER BY j.created_at DESC, j.id DESC LIMIT %s""",
        params,
    ).fetchall()
    return {
        "jobs": rows,
        "next_before_id": str(rows[-1]["id"]) if len(rows) == limit else None,
    }


def audited_workspace(db, account):
    actor, _ = reader(db, account)
    if actor["role"] not in ("owner", "auditor"):
        raise HTTPException(403, "Owner or auditor required")
    return actor["workspace"]


def audit_page(db, *, workspace, limit, before_id):
    """Read the authorized scope. Only platform operators may request all workspaces."""
    clauses = []
    params = []
    if workspace is not None:
        clauses.append("workspace=%s")
        params.append(workspace)
    if before_id is not None:
        clauses.append("id < %s")
        params.append(before_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    rows = db.execute(
        f"""SELECT id, at, actor, workspace, action, target, before_state, after_state,
                   reason, correlation_id
            FROM audit_events {where}
            ORDER BY id DESC LIMIT %s""",
        params,
    ).fetchall()
    return {
        "events": rows,
        "next_before_id": rows[-1]["id"] if len(rows) == limit else None,
    }


def operator_activity(db):
    """Platform monitoring fields only. Keep invoice data, bids and credentials private."""
    agents = db.execute("""
        WITH holds AS (
            SELECT seller, count(*) AS in_use FROM jobs
            WHERE state='RESERVED' AND transport='inbox' GROUP BY seller
        )
        SELECT p.workspace, p.account, p.role, a.credits,
               CASE WHEN p.role='seller' THEN p.capacity END AS capacity,
               COALESCE(h.in_use,0) AS in_use, p.heartbeat,
               CASE WHEN p.revoked THEN 'Revoked'
                    WHEN p.expires_at <= now() THEN 'Expired'
                    WHEN wc.suspended THEN 'Suspended'
                    WHEN p.paused THEN 'Paused'
                    WHEN p.role='buyer' THEN 'Active'
                    WHEN p.heartbeat IS NULL OR p.heartbeat <= now()-interval '60 seconds' THEN 'Offline'
                    WHEN COALESCE(h.in_use,0) >= p.capacity THEN 'Busy'
                    ELSE 'Online' END AS status
        FROM principals p JOIN accounts a ON a.id=p.account
        LEFT JOIN workspace_controls wc ON wc.workspace=p.workspace
        LEFT JOIN holds h ON h.seller=p.account
        WHERE p.role IN ('seller','buyer')
        ORDER BY p.workspace,p.role DESC,p.account
    """).fetchall()
    jobs = db.execute("""
        SELECT p.workspace,j.id,j.state,j.buyer_account,j.seller,j.created_at,
               j.price,j.reserved,t.at AS settled_at,
               j.state='RESERVED' AND COALESCE(j.review_until,j.deadline_at)<=now() AS overdue
        FROM jobs j JOIN principals p ON p.account=j.buyer_account
        LEFT JOIN transfers t ON t.job_id=j.id AND t.phase='SETTLE'
        WHERE p.role='buyer' AND j.transport='inbox'
        ORDER BY j.created_at DESC,j.id DESC LIMIT 100
    """).fetchall()
    return {"agents": agents, "jobs": jobs}
