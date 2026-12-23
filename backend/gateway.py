"""Local A2A HTTP+JSON subset and private exchange messages."""

import hashlib
import json
import os
from secrets import compare_digest, token_urlsafe
from typing import Annotated, Any, Literal, get_args
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Response, Request, Query
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from starlette.concurrency import run_in_threadpool

from backend import documents, operations
from backend.activity import STAGE_SQL, activity
from backend.registry import NAME, SKILL, digest, discover, principal, provision
from backend.exchange import NAMES, handle
from backend.market import close, event, settle
from backend.tasks import TASKS
from backend.routing import Strategy, Weights, DEFAULT_WEIGHTS
from backend.main import JobRequest, PositiveInt32, connect, contains_nul, create_job, lifespan

app = FastAPI(title="A2A Exchange gateway", lifespan=lifespan)
MEDIA = "application/a2a+json"
MAX_RESULT_BYTES = 4096
MAX_RESULT_KEYS = 16
MAX_RESULT_DEPTH = 3
MAX_LIST_ITEMS = 50


def validate_result_bounds(value: Any, depth: int = 1, key_count: list[int] | None = None):
    if key_count is None:
        if not isinstance(value, dict):
            raise ValueError("Delivery result must be a JSON object")
        key_count = [0]
    if depth > MAX_RESULT_DEPTH:
        raise ValueError(f"Delivery result exceeds max depth of {MAX_RESULT_DEPTH}")
    if isinstance(value, dict):
        key_count[0] += len(value)
        if key_count[0] > MAX_RESULT_KEYS:
            raise ValueError(f"Delivery result exceeds max key count of {MAX_RESULT_KEYS}")
        for item in value.values():
            if isinstance(item, (dict, list)):
                validate_result_bounds(item, depth + 1, key_count)
    elif isinstance(value, list):
        if len(value) > MAX_LIST_ITEMS:
            raise ValueError(f"Delivery result list exceeds max items of {MAX_LIST_ITEMS}")
        for item in value:
            if isinstance(item, (dict, list)):
                validate_result_bounds(item, depth + 1, key_count)


def get_db():
    with connect() as db:
        yield db


def identity(
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
    db=Depends(get_db),
):
    if auth:
        row = db.execute(
            """SELECT account FROM principals WHERE token_hash=%s
            AND NOT revoked AND expires_at>clock_timestamp()""",
            (digest(auth.credentials),),
        ).fetchone()
        if row:
            return row["account"]
    tokens = {name: os.getenv("TOKEN_" + name.upper(), "") for name in ["buyer", *NAMES]}
    configured = [v for v in tokens.values() if v]
    if len(set(configured)) != len(configured):
        raise HTTPException(503, "Duplicate agent credentials")
    for name, token in tokens.items():
        if auth and token and compare_digest(token.encode(), auth.credentials.encode()):
            return name
    raise HTTPException(401, "Agent credential required")


def buyer(
    agent=Depends(identity),
    a2a_version: Annotated[str | None, Header()] = None,
    db=Depends(get_db),
):
    if agent != "buyer":
        principal(db, agent, "buyer")
    if a2a_version != "1.0":
        raise HTTPException(400, "Only A2A 1.0 is supported")
    return agent


@app.get("/.well-known/agent-card.json")
def card():
    return {
        "name": "A2A Exchange",
        "version": "0.1.0",
        "description": "Local synthetic invoice marketplace. Async requests only.",
        "supportedInterfaces": [
            {
                "url": os.getenv("GATEWAY_URL", "http://gateway:8100"),
                "protocolBinding": "HTTP+JSON",
                "protocolVersion": "1.0",
            }
        ],
        "capabilities": {},
        "defaultInputModes": ["application/json"],
        "defaultOutputModes": ["application/json"],
        "securitySchemes": {"agent": {"httpAuthSecurityScheme": {"scheme": "Bearer"}}},
        "securityRequirements": [{"schemes": {"agent": {"list": []}}}],
        "skills": [
            {
                "id": "invoice.extract.v1",
                "name": "Invoice extraction",
                "description": "Compare sellers and verify vendor, ID and USD total.",
                "tags": ["invoice", "synthetic"],
            }
        ],
    }


@app.get("/.well-known/marketplace.json")
def marketplace():
    return {
        "schema_version": "marketplace.v1",
        "skill": SKILL,
        "unit": "simulated_credits",
        "pricing_version": "counter.v1",
        "workspace": {
            "skills": {skill: task.modes for skill, task in TASKS.items()},
            "strategies": get_args(Strategy),
            "routing_default": "best_value", "weights": DEFAULT_WEIGHTS,
            "review_seconds": TASKS[SKILL].review_seconds,
        },
        "verifier_modes": ["answer_key"],
        "verifier_versions": ["legacy.v1", "usd.v1"],
        "agent_card": "/.well-known/agent-card.json",
        "auth": {"scheme": "Bearer", "storage": "sha256_hashed_at_rest"},
        "onboarding": {
            "public_registration": False,
            "conformance_steps": [
                "offer_decision_ack_delivery_paid",
                "idempotent_replay_and_409_conflict",
                "invalid_delivery_full_refund",
                "missed_deadline_single_refund",
                "inbox_and_answer_key_isolation",
            ],
        },
        "settlement": {
            "idempotency": "request_id_per_buyer_account",
            "late_or_invalid_outcome": "full_refund",
            "outcomes": ["PAID", "REFUNDED", "UNMATCHED", "UNFUNDED", "CANCELED"],
        },
        "roadmap": {
            "verifier_modes": ["invariant"],
            "canonicalization_version": "canon.v1",
            "unseen_invoice_outcome": "REVIEW_REQUIRED",
        },
    }


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Order(Strict):
    skill: str = SKILL
    routing: Strategy | None = None
    weights: Weights | None = None
    verification: str = "answer_key"

    invoice_id: str = Field(min_length=1, max_length=200)
    budget: PositiveInt32
    deadline_seconds: PositiveInt32
    scenario: Literal["correct"] = "correct"

    @field_validator("invoice_id")
    @classmethod
    def no_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Invalid invoice_id")
        return value

    @model_validator(mode="after")
    def compatible(self):
        if self.skill not in TASKS or self.verification not in TASKS[self.skill].modes:
            raise ValueError("Unsupported task or verification mode")
        if (self.routing == "custom") != (self.weights is not None):
            raise ValueError("Supply quality, cost and speed weights only for custom routing")
        return self


class Part(Strict):
    data: Order
    mediaType: Literal["application/json"] = "application/json"


class Message(Strict):
    messageId: UUID
    role: Literal["ROLE_USER"]
    parts: list[Part] = Field(min_length=1, max_length=1)


class AsyncOnly(Strict):
    returnImmediately: Literal[True]


class Send(Strict):
    message: Message
    configuration: AsyncOnly


def task(job):
    jid = str(job["id"])
    state = {
        "OPEN": "SUBMITTED",
        "CANCELED": "CANCELED",
        "RESERVED": "WORKING",
        "PAID": "COMPLETED",
        "REFUNDED": "FAILED",
        "UNMATCHED": "REJECTED",
        "UNFUNDED": "REJECTED",
    }
    result = dict(
        id=jid,
        contextId=jid,
        status={"state": "TASK_STATE_" + state[job["state"]]},
        metadata=dict(
            outcome=job["state"], seller=job["seller"], credits=job["price"], reason=job["reason"]
        ),
    )
    if job["state"] == "PAID" and job["delivery"]:
        fields = {c["field"]: c["actual"] for c in job["delivery"]}
        result["artifacts"] = [
            {
                "artifactId": str(job["assignment_id"]),
                "parts": [{"data": fields, "mediaType": "application/json"}],
            }
        ]
    return result


def upload_credentials(
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
    a2a_version: Annotated[str | None, Header()] = None,
):
    # End authentication before consuming the body, even for a slow client.
    with connect() as db:
        account = identity(auth, db)
        if account == "buyer":
            raise HTTPException(403, "Workspace buyer required")
        buyer(account, a2a_version, db)
    return account, digest(auth.credentials)


def save_upload(credentials, data, mime):
    text = documents.extract_text(data, mime)
    with connect() as db:
        # Reauthorize after parsing so a revoked or rotated key cannot insert.
        account, token_hash = credentials
        return documents.store(db, account, token_hash, text)


@app.post("/documents", status_code=201)
async def upload(request: Request, credentials=Depends(upload_credentials)):
    if request.headers.get("x-approved-redacted") != "yes":
        raise HTTPException(422, "Confirm approval and redaction before uploading")
    mime = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if mime not in ("application/pdf", "text/plain"):
        raise HTTPException(415, "Expected a PDF or UTF-8 text")
    declared = request.headers.get("content-length", "").strip()
    if declared.isascii() and declared.isdigit():
        significant = declared.lstrip("0") or "0"
        if len(significant) > 19 or int(significant) > documents.MAX_UPLOAD:
            raise HTTPException(413, "Upload exceeds 2 MiB")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > documents.MAX_UPLOAD:
            raise HTTPException(413, "Upload exceeds 2 MiB")
        data.extend(chunk)
    return await run_in_threadpool(save_upload, credentials, data, mime)


@app.delete("/documents/{key}")
def erase_upload(key: str, agent=Depends(buyer), db=Depends(get_db)):
    if "\x00" in key or len(key) > 200:
        raise HTTPException(422, "Invalid upload ID")
    principal(db, agent, "buyer")
    documents.erase(db, agent, key)
    return {"deleted": True}


@app.get("/jobs/{job_id}/input/{assignment}")
def private_input(job_id: UUID, assignment: UUID, agent=Depends(identity), db=Depends(get_db)):
    principal(db, agent, "seller")
    row = db.execute(
        """SELECT i.document FROM jobs j JOIN invoices i ON i.id=j.invoice_id
           JOIN prompts p ON p.job_id=j.id AND p.kind='input' AND p.reply IS NULL
           WHERE j.id=%s AND j.assignment_id=%s AND j.seller=%s AND p.recipient=j.seller
           AND j.state='RESERVED' AND j.review_until IS NULL AND i.buyer_account=j.buyer_account
           AND i.document<>'' AND least(i.purge_at,j.deadline_at)>clock_timestamp()""",
        (job_id, assignment, agent),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Input unavailable")
    return JSONResponse(row, headers={"Cache-Control": "no-store"})


@app.post("/message:send")
def send(body: Send, agent=Depends(buyer), db=Depends(get_db)):
    message = body.message
    order = message.parts[0].data.model_dump()
    policy = {k: order.pop(k) for k in ("skill", "routing", "weights", "verification")}
    if agent == "buyer" and (policy["verification"] != "answer_key" or policy["routing"]):
        raise HTTPException(422, "Configurable policies require a workspace")
    if (agent != "buyer" and "verification" not in message.parts[0].data.model_fields_set
            and not TASKS[policy["skill"]].has_key(order["invoice_id"])):
        policy["verification"] = "review"
    policy["routing"] = policy["routing"] or ("cheapest" if agent == "buyer" else "best_value")
    job = create_job(
        JobRequest(request_id=message.messageId, **order),
        Response(),
        "inbox",
        agent,
        db=db,
        policy=policy,
    )
    return JSONResponse({"task": task(job)}, media_type=MEDIA)


@app.post("/tasks/{job_id}/cancel")
def cancel(job_id: UUID, agent=Depends(buyer), db=Depends(get_db)):
    job = db.execute(
        """SELECT * FROM jobs WHERE id=%s AND transport='inbox'
        AND buyer_account=%s FOR UPDATE""",
        (job_id, agent),
    ).fetchone()
    if not job:
        raise HTTPException(404, "Unknown task")
    if job["state"] == "OPEN":
        reason = "Canceled before reservation"
        close(db, job_id, "CANCELED", reason, job["bids"])
        job.update(state="CANCELED", reason=reason)
    elif job["state"] != "CANCELED":
        raise HTTPException(409, "Job is no longer open")
    return task(job)


@app.get("/tasks/{job_id}")
def get_task(job_id: UUID, agent=Depends(buyer), db=Depends(get_db)):
    job = db.execute(
        f"""SELECT j.*, {STAGE_SQL} AS stage FROM jobs j
            WHERE j.id=%s AND j.transport='inbox' AND j.buyer_account=%s""",
        (job_id, agent),
    ).fetchone()
    if not job:
        raise HTTPException(404, "Unknown task")
    response = task(job)
    response["metadata"].update(
        deadline=job["deadline_at"].isoformat(),
        stage=job["stage"],
        routing=job["routing"], weights=job["weights"], verification=job["verification"],
        review_until=job["review_until"].isoformat() if job["review_until"] else None,
        ranking=[{k: b[k] for k in ("id", "score", "paid", "samples", "remaining")}
                 for b in job["bids"] if "score" in b],
        next_action=job["next_action"].isoformat() if job["next_action"] else None,
        offers=[{k: b[k] for k in ("id", "quote", "eta")} for b in job["bids"]],
        invoice_id=job["invoice_id"],
        budget=job["budget"],
        deadline_seconds=job["deadline_seconds"],
    )
    return JSONResponse(response, media_type=MEDIA)


@app.get("/agents/{agent_id}/messages")
def inbox(
    agent_id: str,
    after: Annotated[int, Query(ge=0, le=9223372036854775807)] = 0,
    agent=Depends(identity),
    db=Depends(get_db),
):
    if agent != agent_id:
        raise HTTPException(403, "Private seller inbox")
    if agent not in NAMES:
        principal(db, agent, "seller")
    return db.execute(
        """SELECT p.id,p.job_id,p.kind,p.payload,p.expires_at
        FROM prompts p JOIN jobs j ON j.id=p.job_id
        WHERE p.recipient=%s AND p.reply IS NULL AND p.id>%s
        AND p.expires_at>clock_timestamp() AND j.next_action IS NOT NULL
        ORDER BY p.id LIMIT 50""",
        (agent, after),
    ).fetchall()


class Reply(Strict):
    prompt_id: int = Field(strict=True, gt=0, le=9223372036854775807)


class Offer(Reply):
    type: Literal["offer"]
    credits: int = Field(strict=True, ge=2, le=2147483647)
    eta: PositiveInt32


class Decision(Reply):
    type: Literal["decision"]
    accept: StrictBool


class Ack(Reply):
    type: Literal["ack"]
    assignment_id: UUID


class Delivery(Reply):
    type: Literal["delivery"]
    assignment_id: UUID
    result: dict[str, Any]

    @field_validator("result")
    @classmethod
    def check_result_bounds(cls, value: dict[str, Any]) -> dict[str, Any]:
        validate_result_bounds(value)
        encoded = json.dumps(value, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(encoded) > MAX_RESULT_BYTES:
            raise ValueError(f"Delivery result exceeds {MAX_RESULT_BYTES} bytes")
        return value


@app.post("/jobs/{job_id}/messages")
def respond(
    job_id: UUID,
    body: Annotated[Offer | Decision | Ack | Delivery, Field(discriminator="type")],
    agent=Depends(identity),
    db=Depends(get_db),
):
    job = db.execute(
        "SELECT * FROM jobs WHERE id=%s AND transport='inbox' FOR UPDATE", (job_id,)
    ).fetchone()
    prompt = db.execute(
        "SELECT * FROM prompts WHERE id=%s AND job_id=%s AND recipient=%s",
        (body.prompt_id, job_id, agent),
    ).fetchone()
    if not job or not prompt:
        raise HTTPException(404, "Unknown prompt")
    payload = body.model_dump(mode="json")
    if len(json.dumps(payload)) > 8192:
        raise HTTPException(422, "Reply too large")
    if contains_nul(payload):
        raise HTTPException(422, "Reply contains invalid characters")
    if prompt["reply"] is None:
        handle(db, job, prompt, payload)
        db.execute("UPDATE prompts SET reply=%s,replied_at=clock_timestamp() WHERE id=%s", (Jsonb(payload), prompt["id"]))
    elif json.dumps(prompt["reply"], sort_keys=True) != json.dumps(payload, sort_keys=True):
        raise HTTPException(409, "Prompt already answered differently")
    return {"acknowledged": prompt["id"], "job_id": job_id}


@app.get("/jobs/{job_id}/receipt")
def receipt(job_id: UUID, agent=Depends(identity), db=Depends(get_db)):
    result = db.execute(
        """SELECT j.id,j.assignment_id,j.seller,j.price,j.state,j.reason,j.skill,
        j.routing,j.weights,j.verification,j.review_until,
        j.created_at,j.deadline_at,j.reserved_at,j.buyer_account,d.document,d.input_hash,
        (SELECT at FROM transfers WHERE job_id=j.id AND phase='SETTLE') AS settled_at,
        ARRAY(SELECT id FROM transfers WHERE job_id=j.id ORDER BY id) AS transfers
        FROM jobs j JOIN invoices d ON d.id=j.invoice_id
        WHERE j.id=%s AND j.transport='inbox' AND (j.seller=%s OR j.buyer_account=%s)""",
        (job_id, agent, agent),
    ).fetchone()
    if not result:
        raise HTTPException(404, "Unknown assignment")
    account = result.pop("buyer_account")
    workspace = account != "buyer"
    if account != agent:
        del result["routing"], result["weights"]
    document = result.pop("document")
    fingerprint = result.pop("input_hash")
    result.update(
        unit="simulated_credits",
        pricing_version="counter.v1",
        verifier_version=TASKS[result["skill"]].verifier_version if workspace else "legacy.v1",
        input_sha256=fingerprint or hashlib.sha256(document.encode()).hexdigest(),
    )
    data = jsonable_encoder(result)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    data["sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    return data


class Review(Strict):
    decision: Literal["accept", "reject"]
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")


@app.put("/jobs/{job_id}/review")
def review(job_id: UUID, body: Review, agent=Depends(identity), db=Depends(get_db)):
    owner = principal(db, agent, "owner")
    job = db.execute(
        """SELECT j.* FROM jobs j JOIN principals p ON p.account=j.buyer_account
           WHERE j.id=%s AND p.workspace=%s AND j.transport='inbox' FOR UPDATE OF j""",
        (job_id, owner["workspace"]),
    ).fetchone()
    if not job:
        raise HTTPException(404, "Unknown job")
    if "\x00" in body.reason:
        raise HTTPException(422, "Invalid review reason")
    if not job["review_until"]:
        raise HTTPException(409, "No result pending review")
    if job["state"] == "RESERVED":
        settle(db, job, None, decision=body.decision, reviewer=agent, reason=body.reason)
        job = db.execute("SELECT * FROM jobs WHERE id=%s", (job_id,)).fetchone()
    # Returning the conflict response commits any expiry refund made above.
    if job["reason"] == "Review expired":
        return JSONResponse({"detail": "Review expired. Credits refunded."}, status_code=409)
    if (job["reviewed_by"] != agent or job["review_reason"] != body.reason
          or (job["state"] == "PAID") != (body.decision == "accept")):
        raise HTTPException(409, "Review already closed")
    return {"state": job["state"], "reason": job["reason"]}


class Limits(Strict):
    per_job: PositiveInt32
    daily: PositiveInt32

    @model_validator(mode="after")
    def check_limits(self):
        if self.per_job > self.daily:
            raise ValueError("Per-job limit cannot exceed the daily limit")
        return self


class Registration(Limits):
    name: str = Field(pattern=NAME)
    role: Literal["buyer", "seller"]
    per_job: PositiveInt32 = 10
    daily: PositiveInt32 = 100
    capacity: PositiveInt32 = 1
    skill: str = Field(default=SKILL, min_length=1, max_length=80)
    hours: int = Field(default=24, strict=True, ge=1, le=168)

    @field_validator("skill")
    @classmethod
    def no_nul_skill(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Invalid skill")
        return value


@app.post("/registry", status_code=201)
def register(body: Registration, agent=Depends(identity), db=Depends(get_db)):
    owner = principal(db, agent, "owner")
    if body.role == "buyer":
        if body.skill != SKILL:
            raise HTTPException(422, "Unsupported grant")
        db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (owner["workspace"],))
        if db.execute(
            "SELECT 1 FROM principals WHERE workspace=%s AND role='buyer'",
            (owner["workspace"],),
        ).fetchone():
            raise HTTPException(409, "Workspace already has a buyer wallet")
    return provision(db, owner["workspace"], **body.model_dump())


@app.post("/registry/{account}/{action}")
def manage(
    account: str,
    action: Literal["pause", "resume", "rotate", "revoke"],
    agent=Depends(identity),
    db=Depends(get_db),
):
    if "\x00" in account or len(account) > 100:
        raise HTTPException(422, "Invalid account")
    owner = principal(db, agent, "owner")
    target = db.execute(
        """SELECT role, revoked FROM principals
        WHERE account=%s AND workspace=%s AND role!='owner' FOR UPDATE""",
        (account, owner["workspace"]),
    ).fetchone()
    if not target:
        raise HTTPException(404, "Unknown agent")
    if action == "rotate":
        token = token_urlsafe(32)
        db.execute(
            """UPDATE principals SET token_hash=%s, revoked=false, heartbeat=NULL,
            expires_at=clock_timestamp()+interval '24 hours' WHERE account=%s""",
            (digest(token), account),
        )
        return dict(account=account, token=token)
    if action == "revoke":
        db.execute("UPDATE principals SET revoked=true WHERE account=%s", (account,))
    else:
        db.execute(
            "UPDATE principals SET paused=%s WHERE account=%s", (action == "pause", account)
        )
    return dict(account=account, action=action)


class SpendingGrant(Limits):
    sellers: list[Annotated[str, Field(pattern=NAME)]] | None = Field(max_length=100)


@app.put("/grant")
def update_grant(body: SpendingGrant, agent=Depends(identity), db=Depends(get_db)):
    workspace = principal(db, agent, "owner")["workspace"]
    allowed = None if body.sellers is None else [f"{workspace}:{name}" for name in body.sellers]
    if not db.execute(
        """UPDATE principals SET per_job=%s,daily=%s,allowed_sellers=%s
        WHERE workspace=%s AND role='buyer'""",
        (body.per_job, body.daily, allowed, workspace),
    ).rowcount:
        raise HTTPException(404, "Register a buyer first")
    return body


class Heartbeat(Strict):
    quote: int = Field(strict=True, ge=2, le=2147483647)
    eta: PositiveInt32


@app.post("/heartbeat")
def heartbeat(body: Heartbeat, agent=Depends(identity), db=Depends(get_db)):
    principal(db, agent, "seller")
    db.execute(
        """UPDATE principals SET heartbeat=clock_timestamp(),quote=%s,eta=%s
        WHERE account=%s""",
        (body.quote, body.eta, agent),
    )
    return {"interval_seconds": 30}


@app.get("/directory")
def directory(agent=Depends(buyer), db=Depends(get_db)):
    return discover(db, principal(db, agent, "buyer")["workspace"])


@app.get("/workspace/activity")
def workspace_activity(agent=Depends(buyer), db=Depends(get_db)):
    principal(db, agent, "buyer")
    return activity(db, agent)


@app.get("/workspace")
def workspace(agent=Depends(buyer), db=Depends(get_db)):
    db.rollback()
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    grant = principal(db, agent, "buyer")
    balance = db.execute("SELECT credits FROM accounts WHERE id=%s", (agent,)).fetchone()
    totals = db.execute(
        """SELECT coalesce(sum(reserved),0) AS held,
        coalesce(sum(price) FILTER(WHERE state IN ('RESERVED','PAID') AND
            reserved_at>=date_trunc('day',clock_timestamp(),'UTC')),0) AS spent
        FROM jobs WHERE buyer_account=%s""",
        (agent,),
    ).fetchone()
    jobs = db.execute(
        """SELECT id,invoice_id,budget,deadline_seconds,state,seller,price,
        reason,created_at FROM jobs WHERE buyer_account=%s AND transport='inbox'
        ORDER BY created_at DESC,id DESC LIMIT 50""",
        (agent,),
    ).fetchall()
    return dict(
        account=agent,
        **balance,
        **totals,
        per_job=grant["per_job"],
        daily=grant["daily"],
        paused=grant["paused"],
        jobs=jobs,
        sellers=discover(db, grant["workspace"]),
        invoices=[r["id"] for r in db.execute(
            "SELECT id FROM invoices WHERE buyer_account IS NULL ORDER BY id")],
        uploads=db.execute(
            """SELECT id,purge_at FROM invoices WHERE buyer_account=%s AND document<>''
               ORDER BY purge_at DESC,id DESC""", (agent,)
        ).fetchall(),
    )


@app.get("/seller/workspace")
def seller_workspace(agent=Depends(identity), db=Depends(get_db)):
    db.rollback()
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    actor = principal(db, agent, "seller")
    credits = db.execute("SELECT credits FROM accounts WHERE id=%s", (agent,)).fetchone()[
        "credits"
    ]
    prompts = db.execute(
        """SELECT p.job_id,p.kind,p.expires_at FROM prompts p
        JOIN jobs j ON j.id=p.job_id WHERE p.recipient=%s AND p.reply IS NULL
        AND p.expires_at>clock_timestamp() AND j.next_action IS NOT NULL
        ORDER BY p.expires_at,p.id LIMIT 50""",
        (agent,),
    ).fetchall()
    jobs = db.execute(
        """SELECT j.id,j.state,j.price,j.deadline_at,j.review_until,j.reason,
        ARRAY(SELECT c->>'field' FROM jsonb_array_elements(j.delivery) c
            WHERE c->>'ok'='false') AS failed_fields,
        ARRAY(SELECT id FROM transfers WHERE job_id=j.id ORDER BY id) AS transfers
        FROM jobs j WHERE j.seller=%s AND j.transport='inbox'
        ORDER BY (j.state='RESERVED') DESC,j.created_at DESC,j.id DESC LIMIT 50""",
        (agent,),
    ).fetchall()
    return dict(
        account=agent,
        paused=actor["paused"],
        credits=credits,
        capacity=actor["capacity"],
        prompts=prompts,
        jobs=jobs,
    )


@app.get("/operations")
def operations_view(agent=Depends(identity), db=Depends(get_db)):
    return operations.overview(db, agent)


@app.get("/operations/jobs/{job_id}")
def job_timeline(job_id: UUID, agent=Depends(identity), db=Depends(get_db)):
    return operations.timeline(db, agent, job_id)


class Objectives(Strict):
    ack_ms: int = Field(strict=True, ge=1, le=300000)
    refund_ms: int = Field(strict=True, ge=1, le=300000)
    target_pct: int = Field(strict=True, ge=1, le=100)


@app.put("/operations/limits")
def limits(body: Limits, agent=Depends(identity), db=Depends(get_db)):
    owner = principal(db, agent, "owner")
    # Do not overwrite an existing seller allowlist when editing only the caps.
    if not db.execute(
        """UPDATE principals SET per_job=%s,daily=%s WHERE workspace=%s AND role='buyer'""",
        (body.per_job, body.daily, owner["workspace"]),
    ).rowcount:
        raise HTTPException(404, "Register a buyer first")
    return body


@app.put("/operations/objectives")
def objectives(body: Objectives, agent=Depends(identity), db=Depends(get_db)):
    owner = principal(db, agent, "owner")
    if not db.execute(
        """UPDATE principals SET ack_ms=%s,refund_ms=%s,target_pct=%s
           WHERE workspace=%s AND role='buyer'""",
        (body.ack_ms, body.refund_ms, body.target_pct, owner["workspace"]),
    ).rowcount:
        raise HTTPException(404, "Register a buyer first")
    return body


class Processing(Strict):
    assignment_id: UUID


@app.post("/jobs/{job_id}/processing")
def processing(job_id: UUID, body: Processing, agent=Depends(identity), db=Depends(get_db)):
    job = db.execute(
        """SELECT state,processing_at,deadline_at FROM jobs
           WHERE id=%s AND seller=%s AND assignment_id=%s AND transport='inbox' FOR UPDATE""",
        (job_id, agent, body.assignment_id),
    ).fetchone()
    if not job:
        raise HTTPException(404, "Unknown assignment")
    principal(db, agent, "seller")
    if job["processing_at"] is not None:
        return {"processing_at": job["processing_at"]}
    started = db.execute(
        """UPDATE jobs SET processing_at=clock_timestamp()
           WHERE id=%s AND state='RESERVED' AND review_until IS NULL AND deadline_at>clock_timestamp()
           AND EXISTS (SELECT 1 FROM prompts WHERE job_id=%s AND recipient=%s AND kind='input')
           RETURNING processing_at""", (job_id, job_id, agent),
    ).fetchone()
    if not started:
        raise HTTPException(409, "Acknowledge an active award first")
    event(db, job_id, f"{agent} → Exchange · processing")
    return started
