"""Owner-only onboarding views for the synthetic invoice sandbox."""

from fastapi import HTTPException

from backend.activity import STAGE_SQL
from backend.registry import discover


def workspace_sellers(db, workspace):
    buyer = db.execute(
        "SELECT account, per_job FROM principals WHERE workspace=%s AND role='buyer'",
        (workspace,),
    ).fetchone()
    sellers = db.execute(
        """SELECT account, skill, capacity, paused, revoked, expires_at, quote, eta,
                  COALESCE(heartbeat > clock_timestamp() - interval '60 seconds'
                      AND expires_at > clock_timestamp() AND NOT revoked, false) AS online
           FROM principals WHERE workspace=%s AND role='seller' ORDER BY account""",
        (workspace,),
    ).fetchall()
    eligible = {item["id"] for item in discover(db, workspace)}
    for seller in sellers:
        seller["eligible"] = seller["account"] in eligible
    return {"buyer": buyer, "sellers": sellers}


def probe_status(db, workspace, job_id):
    # Keep the prompts and receipt consistent while the seller or worker advances.
    job = db.execute(
        f"""SELECT j.id, j.request_id, j.buyer_account, j.probe_seller AS account, j.budget,
                   j.state, j.reason, j.price, j.deadline_at, {STAGE_SQL} AS stage
            FROM jobs j JOIN principals b ON b.account=j.buyer_account
            WHERE j.id=%s AND b.workspace=%s AND j.probe_seller IS NOT NULL
            FOR SHARE OF j""",
        (job_id, workspace),
    ).fetchone()
    if not job:
        raise HTTPException(404, "Unknown conformance test")
    replies = db.execute(
        """SELECT kind FROM prompts WHERE job_id=%s AND recipient=%s AND reply IS NOT NULL""",
        (job_id, job["account"]),
    ).fetchall()
    answered = {p["kind"] for p in replies}
    closed = job["state"] not in ("OPEN", "RESERVED")
    job["terminal"] = closed
    checks = [
        ("Quote received", "quote.request" in answered),
        ("Counter accepted and credits reserved", job["price"] is not None),
        ("Award acknowledged", "award" in answered),
        ("Result delivered", "input" in answered),
        ("Invoice verified and seller paid", job["state"] == "PAID"),
    ]
    job["steps"] = [
        {"name": name, "status": "passed" if ok else "failed" if closed else "pending"}
        for name, ok in checks
    ]
    return job
