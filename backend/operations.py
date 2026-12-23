"""Workspace-only read models. Never serialize raw prompts, checks or principals."""

from fastapi import HTTPException

from backend.activity import STAGE_SQL, activity
from backend.registry import principal


def reader(db, account):
    # All dashboard panels must describe a single committed snapshot.
    db.rollback()
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    actor = principal(db, account)
    if actor["role"] not in ("buyer", "owner"):
        raise HTTPException(403, "Buyer or owner required")
    buyer = db.execute(
        """SELECT account, per_job, daily, ack_ms, refund_ms, target_pct
           FROM principals WHERE workspace=%s AND role='buyer'
             AND (%s OR account=%s)""",
        (actor["workspace"], actor["role"] == "owner", account),
    ).fetchone()
    if not buyer:
        raise HTTPException(409, "Register a buyer first")
    return actor, buyer


def performance(db, workspace, buyer):
    return db.execute(
        """WITH samples AS (
            SELECT j.seller, j.state, j.reason,
                   ceil(extract(epoch FROM coalesce(d.replied_at,t.at)-j.reserved_at)*1000) AS ms
            FROM jobs j JOIN transfers t ON t.job_id=j.id AND t.phase='SETTLE'
            LEFT JOIN prompts d ON d.job_id=j.id AND d.kind='input' AND d.recipient=j.seller
            WHERE j.buyer_account=%s AND t.at >= now()-interval '24 hours'
              AND j.reason NOT IN ('Review expired','Review rejected')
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
        WHERE p.workspace=%s AND p.role!='owner' ORDER BY p.role,p.account""",
        (buyer, workspace),
    ).fetchall()


def reliability(db, buyer):
    # Include outstanding misses. A late response remains a miss after recovery.
    # Old jobs without recorded targets are excluded.
    rows = db.execute(
        """WITH samples AS (
          SELECT j.id,j.seller,j.target_pct,x.metric,x.started,x.finished,x.limit_ms,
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
    summary = dict(role=actor["role"], activity=activity(db, buyer), jobs=jobs)
    if actor["role"] == "buyer":
        summary["grant"] = {k: grant[k] for k in ("account", "per_job", "daily")}
        return summary

    transfers = db.execute(
        """SELECT t.id,t.job_id,t.at,t.phase,t.source,t.destination,t.amount
           FROM transfers t JOIN jobs j ON j.id=t.job_id WHERE j.buyer_account=%s
           ORDER BY t.id DESC LIMIT 100""", (buyer,)
    ).fetchall()
    return dict(
        **summary, grant=grant,
        agents=performance(db, actor["workspace"], buyer),
        reliability=reliability(db, buyer), transfers=transfers,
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

    if job["state"] == "RESERVED" and job["review_until"]:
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
