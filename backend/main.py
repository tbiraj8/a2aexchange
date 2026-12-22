import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from backend.market import event, SELLERS
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 200
DEFAULT_EVENT_LIMIT = 200
MAX_EVENT_LIMIT = 500
MAX_BIGINT = 9223372036854775807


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
            db.execute("INSERT INTO invoices VALUES (%s, %s) ON CONFLICT DO NOTHING",
                       (key, document))


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield


app = FastAPI(title="A2A Exchange", lifespan=lifespan)
PositiveInt32 = Annotated[int, Field(strict=True, gt=0, le=2147483647)]


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    invoice_id: str
    budget: PositiveInt32
    deadline_seconds: PositiveInt32
    scenario: Literal["correct", "wrong_total", "expired"] = "correct"


@app.post("/jobs", status_code=201, responses={200: {"description": "Replay"}})
def submit(job: JobRequest, response: Response):
    return create_job(job, response, "local")


def create_job(job, response, transport):
    values = dict(job.model_dump(), transport=transport)
    with connect() as db:
        if not db.execute("SELECT 1 FROM invoices WHERE id = %s", (job.invoice_id,)).fetchone():
            raise HTTPException(404, "Unknown invoice")
        created = db.execute("""
            INSERT INTO jobs (request_id, invoice_id, budget, deadline_seconds, scenario, transport, deadline_at)
            VALUES (%(request_id)s, %(invoice_id)s, %(budget)s, %(deadline_seconds)s,
                    %(scenario)s, %(transport)s, statement_timestamp() + %(deadline_seconds)s * interval '1 second')
            ON CONFLICT (request_id) DO NOTHING RETURNING *
        """, values).fetchone()
        if created:
            event(db, created["id"], "Invoice extraction requested")
            if transport == "inbox":
                from backend.exchange import invite
                invite(db, created)
            return created

        # A concurrent insert may only become visible in a new statement.
        existing = db.execute("SELECT * FROM jobs WHERE request_id = %s",
                              (job.request_id,)).fetchone()
        if any(existing[key] != value for key, value in values.items()):
            raise HTTPException(409, "Request ID already used with different inputs")
        response.status_code = 200
        return existing


@app.get("/jobs/{job_id}")
def get_job(job_id: UUID):
    with connect() as db:
        job = db.execute("SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()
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
                "SELECT created_at, id FROM jobs WHERE id = %s",
                (before_id,),
            ).fetchone()
            if not cursor:
                raise HTTPException(404, "Unknown cursor job")
            return db.execute(
                """SELECT * FROM jobs
                   WHERE (created_at, id) < (%s, %s)
                   ORDER BY created_at DESC, id DESC LIMIT %s""",
                (cursor["created_at"], cursor["id"], limit),
            ).fetchall()
        return db.execute(
            "SELECT * FROM jobs ORDER BY created_at DESC, id DESC LIMIT %s",
            (limit,),
        ).fetchall()


@app.get("/balances")
def balances():
    with connect() as db:
        return db.execute("SELECT * FROM accounts ORDER BY id").fetchall()


@app.get("/invoices")
def invoices():
    with connect() as db:
        return db.execute("SELECT * FROM invoices ORDER BY id").fetchall()


@app.get("/ledger")
def ledger(
    job_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    before_id: Annotated[int | None, Query(ge=1, le=MAX_BIGINT)] = None,
    after_id: Annotated[int | None, Query(ge=1, le=MAX_BIGINT)] = None,
):
    if before_id is not None and after_id is not None:
        raise HTTPException(400, "Specify at most one of before_id or after_id")
    with connect() as db:
        if job_id:
            if before_id is not None:
                return db.execute(
                    "SELECT * FROM transfers WHERE job_id=%s AND id<%s ORDER BY id DESC LIMIT %s",
                    (job_id, before_id, limit),
                ).fetchall()
            if after_id is not None:
                return db.execute(
                    "SELECT * FROM transfers WHERE job_id=%s AND id>%s ORDER BY id LIMIT %s",
                    (job_id, after_id, limit),
                ).fetchall()
            return db.execute(
                "SELECT * FROM transfers WHERE job_id=%s ORDER BY id LIMIT %s",
                (job_id, limit),
            ).fetchall()
        if before_id is not None:
            return db.execute(
                "SELECT * FROM transfers WHERE id<%s ORDER BY id DESC LIMIT %s",
                (before_id, limit),
            ).fetchall()
        if after_id is not None:
            return db.execute(
                "SELECT * FROM transfers WHERE id>%s ORDER BY id LIMIT %s",
                (after_id, limit),
            ).fetchall()
        return db.execute(
            "SELECT * FROM transfers ORDER BY id DESC LIMIT %s",
            (limit,),
        ).fetchall()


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
                "SELECT * FROM jobs ORDER BY created_at DESC, id DESC LIMIT %s",
                (limit,),
            ).fetchall(),
            "accounts": db.execute("SELECT * FROM accounts ORDER BY id").fetchall(),
            "ledger": db.execute(
                "SELECT * FROM transfers ORDER BY id DESC LIMIT %s",
                (limit,),
            ).fetchall(),
            "events": db.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT %s",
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


@app.get("/jobs/{job_id}/events")
async def stream(job_id: UUID, request: Request):
    import asyncio
    from fastapi.encoders import jsonable_encoder

    start_cursor = parse_last_event_id(request.headers.get("last-event-id"))

    async def updates():
        cursor = start_cursor
        async with await psycopg.AsyncConnection.connect(
                os.environ["DATABASE_URL"], row_factory=dict_row, autocommit=True) as db:
            while True:
                if await request.is_disconnected():
                    return
                status = await db.execute("SELECT next_action FROM jobs WHERE id=%s", (job_id,))
                job = await status.fetchone()
                changes = await db.execute(
                    "SELECT * FROM events WHERE job_id=%s AND id>%s ORDER BY id",
                    (job_id, cursor))
                rows = await changes.fetchall()
                for row in rows:
                    cursor = row["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(jsonable_encoder(row))}\n\n"
                if not job or not job["next_action"]:
                    yield "event: closed\ndata: {}\n\n"
                    return
                await asyncio.sleep(0.5)

    return StreamingResponse(updates(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
