import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Response, Request
from fastapi.responses import StreamingResponse
from backend.market import event, SELLERS
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parent.parent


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


def create_job(job, response, transport, buyer_account="buyer"):
    values = dict(job.model_dump(), transport=transport, buyer_account=buyer_account)
    with connect() as db:
        if not db.execute("SELECT 1 FROM invoices WHERE id = %s", (job.invoice_id,)).fetchone():
            raise HTTPException(404, "Unknown invoice")
        created = db.execute("""
            INSERT INTO jobs (buyer_account, request_id, invoice_id, budget, deadline_seconds, scenario, transport, deadline_at)
            VALUES (%(buyer_account)s, %(request_id)s, %(invoice_id)s, %(budget)s, %(deadline_seconds)s,
                    %(scenario)s, %(transport)s, statement_timestamp() + %(deadline_seconds)s * interval '1 second')
            ON CONFLICT (buyer_account, request_id) DO NOTHING RETURNING *
        """, values).fetchone()
        if created:
            event(db, created["id"], "Invoice extraction requested")
            if transport == "inbox":
                from backend.exchange import invite
                invite(db, created)
            return created

        # A concurrent insert may only become visible in a new statement.
        existing = db.execute("SELECT * FROM jobs WHERE request_id = %s AND buyer_account=%s",
                              (job.request_id,buyer_account)).fetchone()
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
def history():
    with connect() as db:
        return db.execute("SELECT * FROM jobs WHERE buyer_account='buyer' ORDER BY created_at DESC, id DESC").fetchall()


@app.get("/balances")
def balances():
    with connect() as db:
        return db.execute("SELECT * FROM accounts WHERE id IN ('buyer','S01','S02','S03') ORDER BY id").fetchall()


@app.get("/invoices")
def invoices():
    with connect() as db:
        return db.execute("SELECT * FROM invoices ORDER BY id").fetchall()


@app.get("/ledger")
def ledger(job_id: UUID | None = None):
    with connect() as db:
        if job_id:
            return db.execute("SELECT t.* FROM transfers t JOIN jobs j ON j.id=t.job_id WHERE t.job_id=%s AND j.buyer_account='buyer' ORDER BY t.id",
                              (job_id,)).fetchall()
        return db.execute("SELECT t.* FROM transfers t JOIN jobs j ON j.id=t.job_id WHERE j.buyer_account='buyer' ORDER BY t.id DESC").fetchall()


@app.get("/snapshot")
def snapshot():
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return {
            "sellers": [dict(id=s, name=n, quote=q, eta=t) for s,n,q,t in SELLERS],
            "jobs": db.execute("SELECT * FROM jobs WHERE buyer_account='buyer' ORDER BY created_at DESC").fetchall(),
            "accounts": db.execute("SELECT * FROM accounts WHERE id IN ('buyer','S01','S02','S03') ORDER BY id").fetchall(),
            "ledger": db.execute("SELECT t.* FROM transfers t JOIN jobs j ON j.id=t.job_id WHERE j.buyer_account='buyer' ORDER BY t.id DESC").fetchall(),
            "events": db.execute("SELECT e.* FROM events e JOIN jobs j ON j.id=e.job_id WHERE j.buyer_account='buyer' ORDER BY e.id DESC").fetchall(),
        }


@app.get("/jobs/{job_id}/events")
async def stream(job_id: UUID, request: Request):
    import asyncio
    from fastapi.encoders import jsonable_encoder

    async def updates():
        cursor = int(request.headers.get("last-event-id", "0"))
        while True:
            async with await psycopg.AsyncConnection.connect(
                    os.environ["DATABASE_URL"], row_factory=dict_row) as db:
                status = await db.execute("SELECT next_action FROM jobs WHERE id=%s AND buyer_account='buyer'", (job_id,))
                job = await status.fetchone()
                if not job:
                    return
                changes = await db.execute(
                    "SELECT * FROM events WHERE job_id=%s AND id>%s ORDER BY id", (job_id, cursor))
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
