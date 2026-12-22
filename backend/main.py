import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Response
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


app = FastAPI(title="AgentExchange", lifespan=lifespan)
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
    values = job.model_dump()
    with connect() as db:
        if not db.execute("SELECT 1 FROM invoices WHERE id = %s", (job.invoice_id,)).fetchone():
            raise HTTPException(404, "Unknown invoice")
        created = db.execute("""
            INSERT INTO jobs (request_id, invoice_id, budget, deadline_seconds, scenario, deadline_at)
            VALUES (%(request_id)s, %(invoice_id)s, %(budget)s, %(deadline_seconds)s,
                    %(scenario)s, statement_timestamp() + %(deadline_seconds)s * interval '1 second')
            ON CONFLICT (request_id) DO NOTHING RETURNING *
        """, values).fetchone()
        if created:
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
def history():
    with connect() as db:
        return db.execute("SELECT * FROM jobs ORDER BY created_at DESC, id DESC").fetchall()


@app.get("/balances")
def balances():
    with connect() as db:
        return db.execute("SELECT * FROM accounts ORDER BY id").fetchall()


@app.get("/invoices")
def invoices():
    with connect() as db:
        return db.execute("SELECT * FROM invoices ORDER BY id").fetchall()
