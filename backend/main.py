import json
import os
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from backend.controls import awards_block_reason, reconcile_workspace, record_audit
from backend.market import event, SELLERS
from backend.tasks import TASKS
from psycopg.types.json import Jsonb
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, field_validator

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 200
DEFAULT_EVENT_LIMIT = 200
MAX_EVENT_LIMIT = 500
MAX_BIGINT = 9223372036854775807
MAX_SSE_STREAMS = 16
MAX_SSE_SECONDS = 300
_active_sse_streams = 0


def contains_nul(value) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(contains_nul(k) or contains_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(contains_nul(item) for item in value)
    return False


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def initialize():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(77101)")
        db.execute("CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY)")
        for path in sorted((ROOT / "backend/migrations").glob("*.sql")):
            if db.execute("INSERT INTO migrations VALUES (%s) ON CONFLICT DO NOTHING",
                          (path.name,)).rowcount:
                db.execute(path.read_text())
        invoices = json.loads((ROOT / "tests/fixtures/invoices.json").read_text())
        for key, document in invoices.items():
            db.execute("INSERT INTO invoices (id, document) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                       (key, document))


@asynccontextmanager
async def lifespan(app):
    if os.getenv("MIGRATE_ON_STARTUP", "1") != "0":
        initialize()
    yield


app = FastAPI(title="A2A Exchange", lifespan=lifespan)
PositiveInt32 = Annotated[int, Field(strict=True, gt=0, le=2147483647)]


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    invoice_id: str = Field(min_length=1, max_length=200)
    budget: PositiveInt32
    deadline_seconds: PositiveInt32
    scenario: Literal["correct", "wrong_total", "expired"] = "correct"

    @field_validator("invoice_id")
    @classmethod
    def no_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Invalid invoice_id")
        return value


@app.post("/jobs", status_code=201, responses={200: {"description": "Replay"}})
def submit(job: JobRequest, response: Response):
    return create_job(job, response, "local")


def _check_workspace_intake(db, buyer_account, budget):
    grant = db.execute(
        """SELECT workspace, paused, revoked, expires_at, per_job, daily,
                  NOT revoked AND expires_at > clock_timestamp() AS valid
           FROM principals WHERE account=%s AND role='buyer'""",
        (buyer_account,),
    ).fetchone()
    if not grant or not grant["valid"]:
        raise HTTPException(403, "Active workspace permission required")
    blocked = awards_block_reason(db, grant["workspace"])
    if blocked:
        status = 503 if "paused by operator" in blocked else 403
        raise HTTPException(status, blocked)
    reconciliation = reconcile_workspace(db, grant["workspace"])
    if not reconciliation["ok"]:
        record_audit(
            db,
            actor="system",
            workspace=grant["workspace"],
            action="reconciliation.blocked",
            target=buyer_account,
            after={"discrepancy_count": len(reconciliation["discrepancies"])},
            reason="Accounting discrepancy detected during intake",
        )
        db.commit()
        raise HTTPException(503, "Accounting discrepancy detected")
    if grant["paused"]:
        raise HTTPException(403, "Buyer account is paused")
    if budget > grant["per_job"]:
        raise HTTPException(403, "Budget exceeds per-job spending cap")
    spent = db.execute(
        """SELECT COALESCE(sum(price),0) AS spent FROM jobs
           WHERE buyer_account=%s AND state IN ('RESERVED','PAID')
           AND reserved_at>=date_trunc('day',clock_timestamp(),'UTC')""",
        (buyer_account,),
    ).fetchone()["spent"]
    if spent >= grant["daily"]:
        raise HTTPException(403, "Daily spending cap reached")


def create_job(job, response, transport, buyer_account="buyer", db=None, policy=None, *, probe_seller=None):
    values = dict(job.model_dump(), transport=transport, buyer_account=buyer_account, probe_seller=probe_seller)
    if policy:
        values.update(policy)
    with (nullcontext(db) if db is not None else connect()) as conn:
        source = conn.execute(
            """SELECT buyer_account,purge_at>clock_timestamp()+interval '20 minutes' AS usable,
                      document<>'' AS present FROM invoices
               WHERE id=%s AND (buyer_account IS NULL OR buyer_account=%s) FOR SHARE""",
            (job.invoice_id, buyer_account),
        ).fetchone()
        if not source:
            raise HTTPException(404, "Unknown invoice")
        existing = conn.execute(
            "SELECT * FROM jobs WHERE request_id = %s AND buyer_account=%s",
            (job.request_id, buyer_account),
        ).fetchone()
        if existing:
            if any(existing[key] != value for key, value in values.items()):
                raise HTTPException(409, "Request ID already used with different inputs")
            response.status_code = 200
            return existing
        if source["buyer_account"]:
            if not source["usable"] or not source["present"]:
                raise HTTPException(404, "Upload expired or deleted")
            if job.deadline_seconds > 300:
                raise HTTPException(422, "Uploads require a deadline of at most 300s")
        if buyer_account != "buyer":
            task = TASKS[values.get("skill", "invoice.extract.v1")]
            if values.get("verification") != "review" and (
                source["buyer_account"] or not task.has_key(job.invoice_id)
            ):
                raise HTTPException(422, "This invoice requires owner review")
            _check_workspace_intake(conn, buyer_account, job.budget)
        params = dict(values)
        params.setdefault("skill", "invoice.extract.v1")
        params.setdefault("routing", "cheapest")
        params.setdefault("layout_id", None)
        params.setdefault("max_attempts", 1)
        params.setdefault("verification", "answer_key")
        params["weights"] = Jsonb(values["weights"]) if values.get("weights") else None
        created = conn.execute("""
            INSERT INTO jobs (buyer_account, request_id, invoice_id, budget, deadline_seconds, scenario, transport, skill, routing, layout_id, weights, verification, probe_seller, max_attempts, deadline_at)
            VALUES (%(buyer_account)s, %(request_id)s, %(invoice_id)s, %(budget)s, %(deadline_seconds)s,
                    %(scenario)s, %(transport)s, %(skill)s, %(routing)s, %(layout_id)s, %(weights)s, %(verification)s, %(probe_seller)s, %(max_attempts)s,
                    statement_timestamp() + %(deadline_seconds)s * interval '1 second')
            ON CONFLICT (buyer_account, request_id) DO NOTHING RETURNING *
        """, params).fetchone()
        if created:
            event(conn, created["id"], "Invoice extraction requested")
            if transport == "inbox":
                from backend.exchange import invite
                invite(conn, created)
            return created

        # A concurrent insert may only become visible in a new statement.
        existing = conn.execute("SELECT * FROM jobs WHERE request_id = %s AND buyer_account=%s",
                                (job.request_id, buyer_account)).fetchone()
        if any(existing[key] != value for key, value in values.items()):
            raise HTTPException(409, "Request ID already used with different inputs")
        response.status_code = 200
        return existing


@app.get("/jobs/{job_id}")
def get_job(job_id: UUID):
    with connect() as db:
        job = db.execute("SELECT * FROM jobs WHERE id = %s AND buyer_account='buyer'", (job_id,)).fetchone()
        if not job:
            raise HTTPException(404, "Unknown job")
        return job


@app.get("/jobs")
def history(
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    before_id: UUID | None = None,
):
    with connect() as db:
        if before_id:
            cursor = db.execute(
                "SELECT created_at, id FROM jobs WHERE id = %s AND buyer_account='buyer'",
                (before_id,),
            ).fetchone()
            if not cursor:
                raise HTTPException(404, "Unknown cursor job")
            return db.execute(
                """SELECT * FROM jobs
                   WHERE buyer_account='buyer' AND (created_at, id) < (%s, %s)
                   ORDER BY created_at DESC, id DESC LIMIT %s""",
                (cursor["created_at"], cursor["id"], limit),
            ).fetchall()
        return db.execute(
            "SELECT * FROM jobs WHERE buyer_account='buyer' ORDER BY created_at DESC, id DESC LIMIT %s",
            (limit,),
        ).fetchall()


@app.get("/balances")
def balances():
    with connect() as db:
        return db.execute("SELECT * FROM accounts WHERE id IN ('buyer','S01','S02','S03') ORDER BY id").fetchall()


@app.get("/invoices")
def invoices():
    with connect() as db:
        return db.execute("SELECT id,document FROM invoices WHERE buyer_account IS NULL ORDER BY id").fetchall()


@app.get("/ledger")
def ledger(
    job_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    before_id: Annotated[int | None, Query(ge=1, le=MAX_BIGINT)] = None,
    after_id: Annotated[int | None, Query(ge=1, le=MAX_BIGINT)] = None,
):
    if before_id is not None and after_id is not None:
        raise HTTPException(400, "Specify at most one of before_id or after_id")
    query = """
        SELECT t.* FROM transfers t JOIN jobs j ON j.id=t.job_id
        WHERE j.buyer_account='buyer'
    """
    params = []
    if job_id is not None:
        query += " AND t.job_id=%s"
        params.append(job_id)
    if before_id is not None:
        query += " AND t.id<%s"
        params.append(before_id)
    if after_id is not None:
        query += " AND t.id>%s"
        params.append(after_id)
    query += " ORDER BY t.id"
    if before_id is not None or (after_id is None and job_id is None):
        query += " DESC"
    query += " LIMIT %s"
    params.append(limit)
    with connect() as db:
        return db.execute(query, params).fetchall()


@app.get("/snapshot")
def snapshot(
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    event_limit: Annotated[int, Query(ge=1, le=MAX_EVENT_LIMIT)] = DEFAULT_EVENT_LIMIT,
):
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return {
            "sellers": [dict(id=s, name=n, quote=q, eta=t) for s, n, q, t in SELLERS],
            "jobs": db.execute(
                "SELECT * FROM jobs WHERE buyer_account='buyer' ORDER BY created_at DESC, id DESC LIMIT %s",
                (limit,),
            ).fetchall(),
            "accounts": db.execute("SELECT * FROM accounts WHERE id IN ('buyer','S01','S02','S03') ORDER BY id").fetchall(),
            "reserved_total": db.execute(
                "SELECT COALESCE(sum(reserved), 0) AS total FROM jobs WHERE buyer_account='buyer'"
            ).fetchone()["total"],
            "ledger": db.execute(
                """SELECT t.* FROM transfers t JOIN jobs j ON j.id=t.job_id
                   WHERE j.buyer_account='buyer' ORDER BY t.id DESC LIMIT %s""",
                (limit,),
            ).fetchall(),
            "events": db.execute(
                """SELECT e.* FROM events e JOIN jobs j ON j.id=e.job_id
                   WHERE j.buyer_account='buyer' ORDER BY e.id DESC LIMIT %s""",
                (event_limit,),
            ).fetchall(),
        }


def parse_last_event_id(raw: str | None) -> int:
    value = (raw or "").strip()
    if not value:
        return 0
    if not (value.isascii() and value.isdigit()):
        raise HTTPException(400, "Invalid Last-Event-ID header")
    significant = value.lstrip("0") or "0"
    if len(significant) > 19:
        raise HTTPException(400, "Invalid Last-Event-ID header")
    parsed = int(significant)
    if parsed > MAX_BIGINT:
        raise HTTPException(400, "Invalid Last-Event-ID header")
    return parsed


class _TrackedStreamingResponse(StreamingResponse):
    def __init__(self, *args, on_close, **kwargs):
        super().__init__(*args, **kwargs)
        self._on_close = on_close

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._on_close()


@app.get("/jobs/{job_id}/events")
async def stream(job_id: UUID, request: Request):
    import asyncio
    import time
    from fastapi.encoders import jsonable_encoder

    global _active_sse_streams
    start_cursor = parse_last_event_id(request.headers.get("last-event-id"))
    if _active_sse_streams >= MAX_SSE_STREAMS:
        raise HTTPException(
            503,
            "Too many active event streams",
            headers={"Retry-After": "5"},
        )
    _active_sse_streams += 1
    released = False

    def release():
        global _active_sse_streams
        nonlocal released
        if not released:
            released = True
            _active_sse_streams -= 1

    async def updates():
        cursor = start_cursor
        deadline = time.monotonic() + MAX_SSE_SECONDS
        try:
            async with await psycopg.AsyncConnection.connect(
                    os.environ["DATABASE_URL"], row_factory=dict_row, autocommit=True) as db:
                while time.monotonic() < deadline:
                    if await request.is_disconnected():
                        return
                    status = await db.execute(
                        "SELECT next_action FROM jobs WHERE id=%s AND buyer_account='buyer'",
                        (job_id,),
                    )
                    job = await status.fetchone()
                    if not job:
                        return
                    changes = await db.execute(
                        "SELECT * FROM events WHERE job_id=%s AND id>%s ORDER BY id",
                        (job_id, cursor))
                    rows = await changes.fetchall()
                    for row in rows:
                        cursor = row["id"]
                        yield f"id: {cursor}\ndata: {json.dumps(jsonable_encoder(row))}\n\n"
                    if not job["next_action"]:
                        yield "event: closed\ndata: {}\n\n"
                        return
                    await asyncio.sleep(0.5)
        finally:
            release()

    try:
        return _TrackedStreamingResponse(
            updates(),
            on_close=release,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    except BaseException:
        release()
        raise
