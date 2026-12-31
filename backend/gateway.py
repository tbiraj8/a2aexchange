"""Local A2A HTTP+JSON subset and private exchange messages."""

from contextlib import asynccontextmanager
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from secrets import compare_digest
from typing import Annotated, Any, Literal, get_args
from uuid import UUID, uuid4

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Response, Request, Query
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.encoders import jsonable_encoder
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from starlette.concurrency import run_in_threadpool

from backend import api_models as wire, contract, controls, developer, documents, invitations, operations
from backend import admin_auth, cognito
from backend.activity import STAGE_SQL, activity
from backend.registry import (
    NAME, ROTATION_HOURS, SKILL, digest, discover, principal, provision, rotate_credential,
)
from backend.exchange import NAMES, handle
from backend.market import close, event, settle
from backend.tasks import TASKS
from backend.routing import Strategy, Weights, DEFAULT_WEIGHTS, LAYOUT_PATTERN
from backend.main import (
    MIGRATIONS, ROOT, JobRequest, PositiveInt32, connect, contains_nul, create_job, lifespan,
)

OPERATOR_ACCESS = (
    "Operator only. Managed trials require the browser bearer token and its matching session cookie. "
    "Other trials require an operator bearer key and X-Exchange-MFA. "
)


@asynccontextmanager
async def gateway_lifespan(app):
    async with lifespan(app):
        with ConnectionPool(
            os.environ["DATABASE_URL"], kwargs={"row_factory": dict_row},
            min_size=0, max_size=10, timeout=2, open=False,
            check=ConnectionPool.check_connection,
        ) as pool:
            yield {"gateway_pool": pool}


app = FastAPI(
    title="A2A Exchange gateway", version="1.0.0-beta.1", lifespan=gateway_lifespan,
    description="Exchange-Version: 1 is optional and defaults to 1. Buyer calls also require A2A-Version: 1.0.",
    responses={status: {"model": contract.ErrorBody, "description": code}
               for status, code in contract.STATUS_CODES.items()},
)
contract.install(app)
app.include_router(cognito.router)


def correlation_id(request: Request) -> str:
    return getattr(request.state, "correlation_id", str(uuid4()))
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


def get_db(request: Request):
    with request.state.gateway_pool.connection() as db:
        yield db


def identity(
    request: Request,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
    db=Depends(get_db),
):
    if auth:
        if cognito.enabled() and auth.credentials.startswith("browser."):
            return cognito.authenticate(db, request, auth.credentials)
        row = db.execute(
            """SELECT account, role FROM principals WHERE token_hash=%s
            AND NOT revoked AND expires_at>clock_timestamp()""",
            (digest(auth.credentials),),
        ).fetchone()
        if row:
            controls.enforce_rate_limit(db, row["account"])
            if contract.trial() and row["role"] in ("owner", "operator"):
                if cognito.enabled():
                    raise HTTPException(403, "Use managed sign-in")
                admin_auth.require_mfa(row["account"], request.headers.get("X-Exchange-MFA"))
            return row["account"]
    if contract.trial():
        raise HTTPException(401, "Workspace credential required")
    tokens = {name: os.getenv("TOKEN_" + name.upper(), "") for name in ["buyer", *NAMES]}
    configured = [v for v in tokens.values() if v]
    if len(set(configured)) != len(configured):
        raise HTTPException(503, "Duplicate agent credentials")
    for name, token in tokens.items():
        if auth and token and compare_digest(token.encode(), auth.credentials.encode()):
            controls.enforce_rate_limit(db, name)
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
def marketplace(request: Request):
    root = request.scope.get("root_path", "").rstrip("/")
    return {
        "schema_version": "marketplace.v1",
        "api": {"header": contract.HEADER, "default": contract.VERSION,
                "supported": [contract.VERSION], "errors": "error.v1"},
        "mode": "trial" if contract.trial() else "local",
        "skill": SKILL,
        "unit": "simulated_credits",
        "pricing_version": "counter.v1",
        "workspace": {
            "skills": {skill: ("answer_key",) if contract.trial() else task.modes
                       for skill, task in TASKS.items()},
            "strategies": get_args(Strategy),
            "routing_history": {"default": "buyer_skill", "optional_group": "layout_id"},
            "routing_default": "best_value", "weights": DEFAULT_WEIGHTS,
            "review_seconds": TASKS[SKILL].review_seconds,
        },
        "verifier_modes": ["answer_key"],
        "verifier_versions": ["legacy.v1", "usd.v1"],
        "agent_card": root + "/.well-known/agent-card.json",
        "openapi": root + "/openapi.json",
        "auth": {"scheme": "Bearer", "storage": "sha256_hashed_at_rest"},
        "onboarding": {
            "public_registration": False,
            "invitations": {"issue": root + "/invitations", "claim": root + "/invitations/claim",
                            "revoke": root + "/invitations/{invitation_id}", "starts_paused": True},
            "owner": {
                "register": root + "/registry",
                "sellers": root + "/developer/sellers",
                "start_probe": root + "/developer/probes",
                "probe_status": root + "/developer/probes/{job_id}",
            },
            "seller": {
                "heartbeat": root + "/heartbeat",
                "inbox": root + "/agents/{agent_id}/messages",
                "reply": root + "/jobs/{job_id}/messages",
                "receipt": root + "/jobs/{job_id}/receipt",
            },
            "buyer": {
                "version_header": {"A2A-Version": "1.0"},
                "directory": root + "/directory",
                "send": root + "/message:send",
                "task": root + "/tasks/{job_id}",
                "receipt": root + "/jobs/{job_id}/receipt",
            },
            "probe": {"invoice_id": "demo-01", "deadline_seconds": 60,
                      "spends_workspace_credits": True, "targets_one_seller": True},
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
    layout_id: str | None = Field(
        default=None, pattern=LAYOUT_PATTERN,
        description="Opaque template group known before submission. Scopes seller history to this layout.")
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
    request: Request,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
    a2a_version: Annotated[str | None, Header()] = None,
):
    # End authentication before consuming the body, even for a slow client.
    with connect() as db:
        account = identity(request, auth, db)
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
    if contract.trial():
        raise HTTPException(403, "Trial accepts synthetic invoices only")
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


class TaskResponse(JSONResponse):
    media_type = MEDIA


@app.post("/message:send", response_class=TaskResponse, response_model=wire.Submitted,
          response_model_exclude_unset=True)
def send(body: Annotated[Send, Body(media_type=MEDIA)], agent=Depends(buyer), db=Depends(get_db)):
    message = body.message
    order = message.parts[0].data.model_dump()
    policy = {k: order.pop(k) for k in ("skill", "routing", "weights", "verification", "layout_id")}
    if agent == "buyer" and (policy["verification"] != "answer_key" or policy["routing"] or policy["layout_id"]):
        raise HTTPException(422, "Configurable policies require a workspace")
    if (agent != "buyer" and "verification" not in message.parts[0].data.model_fields_set
            and not TASKS[policy["skill"]].has_key(order["invoice_id"])):
        policy["verification"] = "review"
    if contract.trial() and (
        policy["verification"] != "answer_key" or not TASKS[policy["skill"]].has_key(order["invoice_id"])
    ):
        raise HTTPException(403, "Trial requires synthetic invoices with an answer key")
    policy["routing"] = policy["routing"] or ("cheapest" if agent == "buyer" else "best_value")
    job = create_job(
        JobRequest(request_id=message.messageId, **order),
        Response(),
        "inbox",
        agent,
        db=db,
        policy=policy,
    )
    return {"task": task(job)}


@app.post("/tasks/{job_id}/cancel", response_model=wire.Task, response_model_exclude_unset=True)
def cancel(job_id: UUID, request: Request, agent=Depends(buyer), db=Depends(get_db)):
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
        controls.record_audit(
            db, actor=agent, workspace=agent.split(":", 1)[0] if ":" in agent else None,
            action="task.cancel", target=str(job_id), reason=reason,
            before={"state": "OPEN"}, after={"state": "CANCELED"},
            correlation_id=correlation_id(request),
        )
        job.update(state="CANCELED", reason=reason)
    elif job["state"] != "CANCELED":
        raise HTTPException(409, "Job is no longer open")
    return task(job)


@app.get("/tasks/{job_id}", response_model=wire.Task, response_class=TaskResponse, response_model_exclude_unset=True)
def get_task(job_id: UUID, agent=Depends(buyer), db=Depends(get_db)):
    job = db.execute(
        f"""SELECT j.*, {STAGE_SQL} AS stage FROM jobs j
            WHERE j.id=%s AND j.transport='inbox' AND j.buyer_account=%s""",
        (job_id, agent),
    ).fetchone()
    if not job:
        raise HTTPException(404, "Unknown task")
    response = task(job)
    if job["layout_id"]:
        response["metadata"]["layout_id"] = job["layout_id"]
    response["metadata"].update(
        deadline=job["deadline_at"].isoformat(),
        stage=job["stage"],
        routing=job["routing"], weights=job["weights"], verification=job["verification"],
        review_until=job["review_until"].isoformat() if job["review_until"] else None,
        ranking=[{k: b[k] for k in ("id", "score", "paid", "samples", "remaining", "policy_version") if k in b}
                 for b in job["bids"] if "score" in b],
        next_action=job["next_action"].isoformat() if job["next_action"] else None,
        offers=[{k: b[k] for k in ("id", "quote", "eta")} for b in job["bids"]],
        offer_reasons={b["id"]: b["reason"] for b in job["bids"] if "reason" in b},
        invoice_id=job["invoice_id"],
        budget=job["budget"],
        deadline_seconds=job["deadline_seconds"],
    )
    return response


@app.get("/agents/{agent_id}/messages", response_model=list[wire.InboxItem], response_model_exclude_unset=True)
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


@app.post("/jobs/{job_id}/messages", response_model=wire.MessageAck, response_model_exclude_unset=True)
def respond(
    job_id: UUID,
    body: Annotated[Offer | Decision | Ack | Delivery, Field(discriminator="type")],
    agent=Depends(identity),
    db=Depends(get_db),
):
    # Suspension takes the exclusive workspace gate before locking held jobs.
    # A counter acceptance must enter that same gate before its job lock.
    if isinstance(body, Decision) and body.accept and ":" in agent:
        controls.lock_workspace_shared(db, agent.split(":", 1)[0])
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


@app.get("/jobs/{job_id}/receipt", response_model=wire.Receipt, response_model_exclude_unset=True)
def receipt(job_id: UUID, agent=Depends(identity), db=Depends(get_db)):
    return _receipt(db, job_id, agent)


def _receipt(db, job_id, agent):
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
def review(
    job_id: UUID,
    body: Review,
    request: Request,
    agent=Depends(identity),
    db=Depends(get_db),
):
    owner = principal(db, agent, "owner")
    if contract.trial():
        raise HTTPException(403, "Manual settlement disabled in trial")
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
    before_state = job["state"]
    if job["state"] == "RESERVED":
        settle(db, job, None, decision=body.decision, reviewer=agent, reason=body.reason)
        job = db.execute("SELECT * FROM jobs WHERE id=%s", (job_id,)).fetchone()
        if job["state"] != before_state:
            controls.record_audit(
                db,
                actor=agent,
                workspace=owner["workspace"],
                action=f"review.{job['state'].lower()}",
                target=str(job_id),
                before={"state": before_state},
                after={"state": job["state"], "outcome_reason": job["reason"]},
                reason=f"Review {body.decision}" if job["reason"] != "Review expired" else "Review expired",
                correlation_id=correlation_id(request),
            )
    # Returning the conflict response commits any expiry refund made above.
    if job["reason"] == "Review expired":
        return contract.error(request, 409, "Review expired. Credits refunded.", "review_expired")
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
    role: Literal["buyer", "seller", "auditor"]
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


class ReasonBody(Strict):
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def no_nul_reason(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("Invalid reason")
        return value


class RequiredReason(Strict):
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")

    @field_validator("reason")
    @classmethod
    def no_nul_reason(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Invalid reason")
        return value


class AwardsControl(RequiredReason):
    paused: StrictBool
    model_config = ConfigDict(json_schema_extra={"examples": [{"paused": True, "reason": "Incident drill"}]})


class SuspensionControl(RequiredReason):
    suspended: StrictBool
    model_config = ConfigDict(json_schema_extra={"examples": [{"suspended": False, "reason": "Review complete"}]})


@app.get("/developer/starters/{language}")
def download_starter(language: Literal["python", "typescript"]):
    filename = {"python": "seller.py", "typescript": "seller.ts"}[language]
    return FileResponse(
        ROOT / "backend" / "starters" / filename,
        filename=filename,
        media_type="text/plain",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@app.get("/developer/sellers", response_model=wire.Inventory, response_model_exclude_unset=True)
def developer_sellers(agent=Depends(identity), db=Depends(get_db)):
    owner = principal(db, agent, "owner")
    return developer.workspace_sellers(db, owner["workspace"])


class Probe(Strict):
    account: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,39}:[A-Za-z][A-Za-z0-9_-]{0,39}$")
    request_id: UUID
    budget: PositiveInt32


def _probe_result(db, workspace, job_id, response):
    report = developer.probe_status(db, workspace, job_id)
    buyer_account = report.pop("buyer_account")
    report["receipt"] = (
        _receipt(db, job_id, buyer_account) if report["stage"] == "closed" else None
    )
    if not report["terminal"]:
        response.headers["Retry-After"] = "1"
    return report


@app.post(
    "/developer/probes", status_code=201, response_model=wire.ProbeReport,
    responses={
        200: {"model": wire.ProbeReport, "description": "Existing request, no additional charge"},
        201: {"description": "Created", "headers": {
            "Location": {"schema": {"type": "string"}, "description": "Poll this job path"},
            "Retry-After": {"schema": {"type": "integer"}, "description": "Seconds until polling"},
        }},
        409: {"description": "Seller unavailable, buyer missing or request ID conflict"},
    },
)
def run_probe(body: Probe, request: Request, response: Response, agent=Depends(identity), db=Depends(get_db)):
    """Owner only. Send a synthetic invoice to one seller using the buyer's simulated credits.

    Retry an uncertain submission with identical account, budget and request_id.
    Follow Location using the same owner key until terminal is true.
    """
    workspace = principal(db, agent, "owner")["workspace"]
    if not db.execute(
        "SELECT 1 FROM principals WHERE account=%s AND workspace=%s AND role='seller'",
        (body.account, workspace),
    ).fetchone():
        raise HTTPException(404, "Unknown seller")
    buyer_row = db.execute(
        "SELECT account FROM principals WHERE workspace=%s AND role='buyer'", (workspace,)
    ).fetchone()
    if not buyer_row:
        raise HTTPException(409, "Register a buyer first")
    # Reuse normal grant, control, idempotency and settlement checks. Only the
    # fixed synthetic task may be targeted, never an arbitrary buyer document.
    response.status_code = 201
    job = create_job(
        JobRequest(request_id=body.request_id, invoice_id="demo-01",
                   budget=body.budget, deadline_seconds=60),
        response, "inbox", buyer_row["account"], db=db, probe_seller=body.account,
    )
    if response.status_code == 201:
        controls.record_audit(
            db, actor=agent, workspace=workspace, action="developer.probe",
            target=str(job["id"]), after={"account": body.account, "budget": body.budget},
            correlation_id=correlation_id(request),
        )
    response.headers["Location"] = request.url_for("get_probe", job_id=job["id"]).path
    return _probe_result(db, workspace, job["id"], response)


@app.get("/developer/probes/{job_id}", response_model=wire.ProbeReport, response_model_exclude_unset=True)
def get_probe(job_id: UUID, response: Response, agent=Depends(identity), db=Depends(get_db)):
    owner = principal(db, agent, "owner")
    return _probe_result(db, owner["workspace"], job_id, response)


@app.post("/invitations", status_code=201, response_model=invitations.Issued)
def invite_seller(body: invitations.Invite, request: Request, agent=Depends(identity), db=Depends(get_db)):
    """Owner only. Deliver the returned one-time token privately to the invited seller."""
    return invitations.issue(db, agent, body, correlation_id(request))


@app.delete("/invitations/{invitation_id}", status_code=204)
def revoke_invite(invitation_id: UUID, request: Request, agent=Depends(identity), db=Depends(get_db)):
    """Cancel an unclaimed invitation. Use registry revocation for an issued key."""
    invitations.revoke(db, agent, invitation_id, correlation_id(request))


@app.post("/invitations/claim", status_code=201, response_model=wire.Credential)
def claim_invite(request: Request,
                 auth: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
                 db=Depends(get_db)):
    """Supply the invitation as a bearer credential. Owner activation is required."""
    if not auth or not auth.credentials.startswith("invite_"):
        raise HTTPException(401, "Active invitation required")
    return invitations.claim(db, auth.credentials, correlation_id(request))


@app.get("/ready")
def ready(db=Depends(get_db)):
    """Verify database connectivity and required schema before accepting traffic."""
    if contract.trial():
        if cognito.enabled():
            cognito.configuration()
            if not db.execute("SELECT to_regclass('browser_sessions') AS sessions").fetchone()["sessions"]:
                raise HTTPException(503, "Database migration required")
        else:
            admin_auth.configuration()
    if not db.execute(
        """SELECT to_regclass('migrations') IS NOT NULL
        AND to_regclass('seller_invites') IS NOT NULL AND EXISTS (
            SELECT 1 FROM pg_attribute WHERE attrelid=to_regclass('jobs')
            AND attname='layout_id' AND NOT attisdropped
        ) AS ready"""
    ).fetchone()["ready"]:
        raise HTTPException(503, "Database migration required")
    applied = {row["name"] for row in db.execute("SELECT name FROM migrations")}
    if not MIGRATIONS or any(path.name not in applied for path in MIGRATIONS):
        raise HTTPException(503, "Database migration required")
    return {"ready": True}


@app.post("/registry", status_code=201, response_model=wire.Credential)
def register(
    body: Registration,
    request: Request,
    agent=Depends(identity),
    db=Depends(get_db),
):
    owner = principal(db, agent, "owner")
    if contract.trial() and body.role == "seller":
        raise HTTPException(403, "Use seller invitations in trial")
    if body.role == "buyer":
        if body.skill != SKILL:
            raise HTTPException(422, "Unsupported grant")
        db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (owner["workspace"],))
        if db.execute(
            "SELECT 1 FROM principals WHERE workspace=%s AND role='buyer'",
            (owner["workspace"],),
        ).fetchone():
            raise HTTPException(409, "Workspace already has a buyer wallet")
    created = provision(db, owner["workspace"], **body.model_dump())
    controls.record_audit(
        db,
        actor=agent,
        workspace=owner["workspace"],
        action="principal.register",
        target=created["account"],
        after={
            "role": body.role,
            "per_job": body.per_job,
            "daily": body.daily,
            "capacity": body.capacity,
            "skill": body.skill,
            "hours": body.hours,
        },
        correlation_id=correlation_id(request),
    )
    return created


@app.post("/registry/{account}/{action}")
def manage(
    account: str,
    action: Literal["pause", "resume", "rotate", "revoke"],
    request: Request,
    body: ReasonBody | None = None,
    agent=Depends(identity),
    db=Depends(get_db),
):
    if "\x00" in account or len(account) > 100:
        raise HTTPException(422, "Invalid account")
    owner = principal(db, agent, "owner")
    target = db.execute(
        """SELECT role, revoked, paused FROM principals
        WHERE account=%s AND workspace=%s AND role NOT IN ('owner','operator') FOR UPDATE""",
        (account, owner["workspace"]),
    ).fetchone()
    if not target:
        raise HTTPException(404, "Unknown agent")
    reason = body.reason.strip() if body and body.reason else None
    before = {"role": target["role"], "revoked": target["revoked"], "paused": target["paused"]}
    if action == "rotate":
        token = rotate_credential(db, owner["workspace"], account, target["role"])
        controls.record_audit(
            db,
            actor=agent,
            workspace=owner["workspace"],
            action="principal.rotate",
            target=account,
            before=before,
            after={**before, "revoked": False, "hours": ROTATION_HOURS},
            reason=reason,
            correlation_id=correlation_id(request),
        )
        return dict(account=account, token=token)
    if action == "revoke":
        db.execute("UPDATE principals SET revoked=true WHERE account=%s", (account,))
        after = {**before, "revoked": True}
    else:
        paused = action == "pause"
        db.execute(
            "UPDATE principals SET paused=%s WHERE account=%s", (paused, account)
        )
        after = {**before, "paused": paused}
    controls.record_audit(
        db,
        actor=agent,
        workspace=owner["workspace"],
        action=f"principal.{action}",
        target=account,
        before=before,
        after=after,
        reason=reason,
        correlation_id=correlation_id(request),
    )
    return dict(account=account, action=action)


class SpendingGrant(Limits):
    sellers: list[Annotated[str, Field(pattern=NAME)]] | None = Field(max_length=100)


@app.put("/grant")
def update_grant(
    body: SpendingGrant,
    request: Request,
    agent=Depends(identity),
    db=Depends(get_db),
):
    workspace = principal(db, agent, "owner")["workspace"]
    before = db.execute(
        """SELECT account, per_job, daily, allowed_sellers
           FROM principals WHERE workspace=%s AND role='buyer' FOR UPDATE""",
        (workspace,),
    ).fetchone()
    if not before:
        raise HTTPException(404, "Register a buyer first")
    allowed = None if body.sellers is None else [f"{workspace}:{name}" for name in body.sellers]
    db.execute(
        """UPDATE principals SET per_job=%s,daily=%s,allowed_sellers=%s
        WHERE account=%s""",
        (body.per_job, body.daily, allowed, before["account"]),
    )
    controls.record_audit(
        db,
        actor=agent,
        workspace=workspace,
        action="grant.update",
        target=before["account"],
        before={k: before[k] for k in ("per_job", "daily", "allowed_sellers")},
        after={"per_job": body.per_job, "daily": body.daily, "allowed_sellers": allowed},
        correlation_id=correlation_id(request),
    )
    return body


class Heartbeat(Strict):
    quote: int = Field(strict=True, ge=2, le=2147483647)
    eta: PositiveInt32


@app.post("/heartbeat", response_model=wire.HeartbeatAck, response_model_exclude_unset=True)
def heartbeat(body: Heartbeat, agent=Depends(identity), db=Depends(get_db)):
    principal(db, agent, "seller")
    db.execute(
        """UPDATE principals SET heartbeat=clock_timestamp(),quote=%s,eta=%s
        WHERE account=%s""",
        (body.quote, body.eta, agent),
    )
    return {"interval_seconds": 30}


@app.get("/directory", response_model=list[wire.Listing], response_model_exclude_unset=True)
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
    global_state = controls.system_status(db)
    ws_state = controls.workspace_status(db, grant["workspace"])
    return dict(
        account=agent,
        **balance,
        **totals,
        per_job=grant["per_job"],
        daily=grant["daily"],
        paused=grant["paused"],
        awards_paused=global_state["awards_paused"],
        workspace_suspended=ws_state["suspended"],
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


@app.get("/workspace/jobs")
def workspace_jobs(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before_id: UUID | None = None,
    agent=Depends(buyer),
    db=Depends(get_db),
):
    principal(db, agent, "buyer")
    clauses = ["buyer_account=%s", "transport='inbox'"]
    params: list[Any] = [agent]
    if before_id is not None:
        cursor = db.execute(
            "SELECT created_at, id FROM jobs WHERE id=%s AND buyer_account=%s AND transport='inbox'",
            (before_id, agent),
        ).fetchone()
        if not cursor:
            raise HTTPException(404, "Unknown cursor job")
        clauses.append("(created_at, id) < (%s, %s)")
        params.extend([cursor["created_at"], cursor["id"]])
    params.append(limit)
    rows = db.execute(
        f"""SELECT id,invoice_id,budget,deadline_seconds,state,seller,price,
            reason,created_at FROM jobs WHERE {' AND '.join(clauses)}
            ORDER BY created_at DESC,id DESC LIMIT %s""",
        params,
    ).fetchall()
    return {
        "jobs": rows,
        "next_before_id": str(rows[-1]["id"]) if len(rows) == limit else None,
    }


@app.get("/operations")
def operations_view(request: Request, agent=Depends(identity), db=Depends(get_db)):
    result = operations.overview(db, agent)
    if agent == "preview:owner":
        cognito.confirm_access(db, request)
    return result


@app.get("/operations/jobs")
def operations_jobs(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before_id: UUID | None = None,
    state: Literal[
        "OPEN", "RESERVED", "PAID", "REFUNDED", "UNMATCHED", "UNFUNDED", "CANCELED"
    ] | None = None,
    seller: str | None = Query(default=None, max_length=100),
    q: str | None = Query(default=None, max_length=100),
    agent=Depends(identity),
    db=Depends(get_db),
):
    if (seller and "\x00" in seller) or (q and "\x00" in q):
        raise HTTPException(422, "Invalid filter")
    return operations.list_jobs(db, agent, limit=limit, before_id=before_id, state=state, seller=seller, q=q)


@app.get("/operations/jobs/{job_id}")
def job_timeline(job_id: UUID, agent=Depends(identity), db=Depends(get_db)):
    return operations.timeline(db, agent, job_id)


@app.get("/operations/audit")
def operations_audit(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before_id: Annotated[int | None, Query(ge=1, le=9223372036854775807)] = None,
    agent=Depends(identity),
    db=Depends(get_db),
):
    return operations.list_audit(db, agent, limit=limit, before_id=before_id)


@app.get("/operations/reconciliation")
def operations_reconciliation(agent=Depends(identity), db=Depends(get_db)):
    actor, _ = operations.reader(db, agent)
    if actor["role"] not in ("owner", "auditor"):
        raise HTTPException(403, "Owner or auditor required")
    return controls.reconcile_workspace(db, actor["workspace"])


def _normalize_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


@app.get("/operations/statement")
def operations_statement(
    format: Literal["json", "csv"] = "json",
    job_id: UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    agent=Depends(identity),
    db=Depends(get_db),
):
    actor, grant = operations.reader(db, agent)
    since_utc = _normalize_utc(since)
    until_utc = _normalize_utc(until)
    if since_utc is not None and until_utc is not None and since_utc > until_utc:
        raise HTTPException(422, "since cannot be after until")
    data = controls.statement(
        db, actor["workspace"], grant["account"], job_id=job_id, since=since_utc, until=until_utc
    )
    if format == "csv":
        return PlainTextResponse(
            controls.statement_csv(data),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="statement-{actor["workspace"]}.csv"',
                "Cache-Control": "no-store",
            },
        )
    return data


class Objectives(Strict):
    ack_ms: int = Field(strict=True, ge=1, le=300000)
    refund_ms: int = Field(strict=True, ge=1, le=300000)
    target_pct: int = Field(strict=True, ge=1, le=100)


@app.put("/operations/limits")
def limits(
    body: Limits,
    request: Request,
    agent=Depends(identity),
    db=Depends(get_db),
):
    owner = principal(db, agent, "owner")
    before = db.execute(
        """SELECT account, per_job, daily FROM principals
           WHERE workspace=%s AND role='buyer' FOR UPDATE""",
        (owner["workspace"],),
    ).fetchone()
    if not before:
        raise HTTPException(404, "Register a buyer first")
    # Do not overwrite an existing seller allowlist when editing only the caps.
    db.execute(
        """UPDATE principals SET per_job=%s,daily=%s WHERE account=%s""",
        (body.per_job, body.daily, before["account"]),
    )
    controls.record_audit(
        db,
        actor=agent,
        workspace=owner["workspace"],
        action="limits.update",
        target=before["account"],
        before={"per_job": before["per_job"], "daily": before["daily"]},
        after={"per_job": body.per_job, "daily": body.daily},
        correlation_id=correlation_id(request),
    )
    return body


@app.put("/operations/objectives")
def objectives(
    body: Objectives,
    request: Request,
    agent=Depends(identity),
    db=Depends(get_db),
):
    owner = principal(db, agent, "owner")
    before = db.execute(
        """SELECT account, ack_ms, refund_ms, target_pct FROM principals
           WHERE workspace=%s AND role='buyer' FOR UPDATE""",
        (owner["workspace"],),
    ).fetchone()
    if not before:
        raise HTTPException(404, "Register a buyer first")
    db.execute(
        """UPDATE principals SET ack_ms=%s,refund_ms=%s,target_pct=%s
           WHERE account=%s""",
        (body.ack_ms, body.refund_ms, body.target_pct, before["account"]),
    )
    controls.record_audit(
        db,
        actor=agent,
        workspace=owner["workspace"],
        action="objectives.update",
        target=before["account"],
        before={k: before[k] for k in ("ack_ms", "refund_ms", "target_pct")},
        after={"ack_ms": body.ack_ms, "refund_ms": body.refund_ms, "target_pct": body.target_pct},
        correlation_id=correlation_id(request),
    )
    return body


@app.get(
    "/operator/overview", response_model=wire.OperatorOverview, tags=["Operator"],
    description=OPERATOR_ACCESS + "Read a consistent platform snapshot with all-time workspace totals, buyer and seller status and up to 100 recent jobs. Excludes invoice contents and bids.",
)
def operator_overview(request: Request, agent=Depends(identity), db=Depends(get_db)):
    db.rollback()
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    principal(db, agent, "operator")
    global_state = controls.system_status(db)
    reconciliation = controls.reconcile_all(db)
    reconcile_by_ws = {r["workspace"]: r for r in reconciliation["workspaces"]}
    workspaces = db.execute(
        """SELECT p.workspace, p.account AS buyer_account, a.credits,
                  COALESCE(wc.suspended, false) AS suspended, wc.reason AS suspended_reason,
                  COALESCE(sum(j.reserved), 0) AS held,
                  count(j.id) FILTER (WHERE j.state IN ('OPEN','RESERVED')) AS active_jobs,
                  count(j.id) FILTER (WHERE j.state='PAID') AS paid,
                  count(j.id) FILTER (WHERE j.state='REFUNDED') AS refunded,
                  count(j.id) FILTER (WHERE j.state='UNMATCHED') AS unmatched,
                  count(j.id) FILTER (WHERE j.state='UNFUNDED') AS unfunded,
                  count(j.id) FILTER (WHERE j.state='CANCELED') AS canceled,
                  count(j.id) FILTER (WHERE j.state='RESERVED'
                      AND COALESCE(j.review_until, j.deadline_at)<=now()) AS overdue_jobs
           FROM principals p
           JOIN accounts a ON a.id=p.account
           LEFT JOIN workspace_controls wc ON wc.workspace=p.workspace
           LEFT JOIN jobs j ON j.buyer_account=p.account AND j.transport='inbox'
           WHERE p.role='buyer'
           GROUP BY p.workspace, p.account, a.credits, wc.suspended, wc.reason
           ORDER BY p.workspace"""
    ).fetchall()
    for ws in workspaces:
        rec = reconcile_by_ws.get(ws["workspace"], {"ok": True, "discrepancies": []})
        ws["reconciled"] = rec["ok"]
        ws["discrepancy_count"] = len(rec["discrepancies"])
    activity_snapshot = operations.operator_activity(db)
    if reconciliation["ok"]:
        cognito.confirm_access(db, request)
    return {
        "controls": global_state,
        "reconciled": reconciliation["ok"],
        "workspaces": workspaces,
        **activity_snapshot,
    }


@app.get(
    "/operator/audit", response_model=wire.OperatorAudit, tags=["Operator"],
    description=OPERATOR_ACCESS + "List audit events in descending ID order. Filter by workspace or omit the filter to include platform events. Pass next_before_id as before_id to continue.",
)
def operator_audit(
    workspace: str | None = Query(default=None, pattern=NAME),
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before_id: Annotated[int | None, Query(ge=1, le=9223372036854775807)] = None,
    agent=Depends(identity),
    db=Depends(get_db),
):
    principal(db, agent, "operator")
    clauses = []
    params: list[Any] = []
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


@app.get(
    "/operator/reconciliation", response_model=wire.OperatorReconciliation, tags=["Operator"],
    description=OPERATOR_ACCESS + "Check account balances and job transfers, including local-demo. Inspect ok and discrepancies even on HTTP 200. This check does not repair data.",
)
def operator_reconciliation(agent=Depends(identity), db=Depends(get_db)):
    db.rollback()
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    principal(db, agent, "operator")
    return controls.reconcile_all(db)


@app.put(
    "/operator/awards", response_model=wire.AwardStatus, tags=["Operator"],
    description=OPERATOR_ACCESS + "Pause or resume new awards across all workspaces. Existing reservations remain in place and refunds continue. The reason is audited.",
)
def operator_awards(
    body: AwardsControl,
    request: Request,
    agent=Depends(identity),
    db=Depends(get_db),
):
    principal(db, agent, "operator")
    before = db.execute(
        "SELECT awards_paused, paused_reason FROM system_controls WHERE id=1 FOR UPDATE"
    ).fetchone()
    db.execute(
        """UPDATE system_controls
           SET awards_paused=%s, paused_reason=%s, updated_by=%s, updated_at=clock_timestamp()
           WHERE id=1""",
        (body.paused, body.reason.strip(), agent),
    )
    controls.record_audit(
        db,
        actor=agent,
        action="operator.awards_paused" if body.paused else "operator.awards_resumed",
        target="system",
        before=before,
        after={"awards_paused": body.paused, "paused_reason": body.reason.strip()},
        reason=body.reason.strip(),
        correlation_id=correlation_id(request),
    )
    return controls.system_status(db)


@app.put(
    "/operator/workspaces/{workspace}/suspension", response_model=wire.SuspensionStatus, tags=["Operator"],
    description=OPERATOR_ACCESS + "Suspend or restore one workspace. Suspension refunds all reserved jobs immediately. Restoration cannot reverse refunds. The reason is audited.",
)
def operator_suspend(
    workspace: str,
    body: SuspensionControl,
    request: Request,
    agent=Depends(identity),
    db=Depends(get_db),
):
    principal(db, agent, "operator")
    if not re.fullmatch(NAME, workspace):
        raise HTTPException(422, "Invalid workspace")
    if not db.execute(
        "SELECT 1 FROM principals WHERE workspace=%s AND role<>'operator' LIMIT 1", (workspace,)
    ).fetchone():
        raise HTTPException(404, "Unknown workspace")
    # Serialize even the first suspension, when there is no row to lock.
    db.execute("SELECT pg_advisory_xact_lock(1, hashtext(%s))", (workspace,))
    before = controls.workspace_status(db, workspace)
    db.execute(
        """INSERT INTO workspace_controls (workspace, suspended, reason, updated_by, updated_at)
           VALUES (%s, %s, %s, %s, clock_timestamp())
           ON CONFLICT (workspace) DO UPDATE
           SET suspended=EXCLUDED.suspended, reason=EXCLUDED.reason,
               updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at""",
        (workspace, body.suspended, body.reason.strip(), agent),
    )
    if body.suspended:
        # Closing the assignments also closes inbox, private input and delivery
        # access. Lock all jobs before touching their accounts.
        holds = db.execute(
            """SELECT j.* FROM jobs j JOIN principals p ON p.account=j.buyer_account
               WHERE p.workspace=%s AND j.state='RESERVED'
               ORDER BY j.id FOR UPDATE OF j""",
            (workspace,),
        ).fetchall()
        for job in holds:
            settle(db, job, None, suspended=True)
    controls.record_audit(
        db,
        actor=agent,
        workspace=workspace,
        action="operator.workspace_suspended" if body.suspended else "operator.workspace_restored",
        target=workspace,
        before={"suspended": before["suspended"], "reason": before["reason"]},
        after={"suspended": body.suspended, "reason": body.reason.strip()},
        reason=body.reason.strip(),
        correlation_id=correlation_id(request),
    )
    return controls.workspace_status(db, workspace)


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
