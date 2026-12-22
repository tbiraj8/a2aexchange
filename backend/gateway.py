"""Local A2A HTTP+JSON subset and private exchange messages."""
import json
import os
from secrets import compare_digest
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from backend.exchange import NAMES, handle
from backend.main import JobRequest, PositiveInt32, connect, create_job, lifespan

app = FastAPI(title="A2A Exchange gateway", lifespan=lifespan)
MEDIA = "application/a2a+json"
MAX_RESULT_BYTES = 4096
MAX_RESULT_KEYS = 16
MAX_RESULT_DEPTH = 2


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
        for item in value:
            if isinstance(item, (dict, list)):
                validate_result_bounds(item, depth + 1, key_count)


def identity(auth: Annotated[HTTPAuthorizationCredentials | None,
                             Depends(HTTPBearer(auto_error=False))]):
    tokens = {name: os.getenv("TOKEN_" + name.upper(), "") for name in ["buyer", *NAMES]}
    configured = [v for v in tokens.values() if v]
    if len(set(configured)) != len(configured):
        raise HTTPException(503, "Duplicate agent credentials")
    for name, token in tokens.items():
        if auth and token and compare_digest(token.encode(), auth.credentials.encode()):
            return name
    raise HTTPException(401, "Agent credential required")


def buyer(agent=Depends(identity), a2a_version: Annotated[str | None, Header()] = None):
    if agent != "buyer":
        raise HTTPException(403, "Buyer only")
    if a2a_version != "1.0":
        raise HTTPException(400, "Only A2A 1.0 is supported")


@app.get("/.well-known/agent-card.json")
def card():
    return {
        "name": "A2A Exchange", "version": "0.1.0",
        "description": "Local synthetic invoice marketplace. Async requests only.",
        "supportedInterfaces": [{"url": os.getenv("GATEWAY_URL", "http://gateway:8100"),
                                 "protocolBinding": "HTTP+JSON", "protocolVersion": "1.0"}],
        "capabilities": {}, "defaultInputModes": ["application/json"],
        "defaultOutputModes": ["application/json"],
        "securitySchemes": {"agent": {"httpAuthSecurityScheme": {"scheme": "Bearer"}}},
        "securityRequirements": [{"schemes": {"agent": {"list": []}}}],
        "skills": [{"id": "invoice.extract.v1", "name": "Invoice extraction",
                    "description": "Compare sellers and verify vendor, ID and USD total.",
                    "tags": ["invoice", "synthetic"]}],
    }


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Order(Strict):
    invoice_id: str
    budget: PositiveInt32
    deadline_seconds: PositiveInt32
    scenario: Literal["correct"] = "correct"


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
    state = {"OPEN": "SUBMITTED", "RESERVED": "WORKING", "PAID": "COMPLETED",
             "REFUNDED": "FAILED", "UNMATCHED": "REJECTED", "UNFUNDED": "REJECTED"}
    result = dict(id=jid, contextId=jid, status={"state": "TASK_STATE_" + state[job["state"]]},
                  metadata=dict(outcome=job["state"], seller=job["seller"],
                                credits=job["price"], reason=job["reason"]))
    if job["state"] == "PAID":
        fields = {c["field"]: c["actual"] for c in job["delivery"]}
        result["artifacts"] = [{"artifactId": str(job["assignment_id"]),
                                "parts": [{"data": fields, "mediaType": "application/json"}]}]
    return result


@app.post("/message:send", dependencies=[Depends(buyer)])
def send(body: Send):
    message = body.message
    job = create_job(JobRequest(request_id=message.messageId,
                                **message.parts[0].data.model_dump()), Response(), "inbox")
    return JSONResponse({"task": task(job)}, media_type=MEDIA)


@app.get("/tasks/{job_id}", dependencies=[Depends(buyer)])
def get_task(job_id: UUID):
    with connect() as db:
        job = db.execute("SELECT * FROM jobs WHERE id=%s AND transport='inbox'",
                         (job_id,)).fetchone()
        if not job:
            raise HTTPException(404, "Unknown task")
        return JSONResponse(task(job), media_type=MEDIA)


@app.get("/agents/{agent_id}/messages")
def inbox(agent_id: str, after: int = 0, agent=Depends(identity)):
    if agent != agent_id or agent not in NAMES:
        raise HTTPException(403, "Private seller inbox")
    with connect() as db:
        return db.execute("""SELECT p.id,p.job_id,p.kind,p.payload,p.expires_at
            FROM prompts p JOIN jobs j ON j.id=p.job_id
            WHERE p.recipient=%s AND p.reply IS NULL AND p.id>%s
            AND p.expires_at>clock_timestamp() AND j.next_action IS NOT NULL
            ORDER BY p.id LIMIT 50""", (agent, after)).fetchall()


class Reply(Strict):
    prompt_id: PositiveInt32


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
def respond(job_id: UUID, body: Annotated[Offer | Decision | Ack | Delivery,
                                          Field(discriminator="type")], agent=Depends(identity)):
    with connect() as db:
        job = db.execute("SELECT * FROM jobs WHERE id=%s AND transport='inbox' FOR UPDATE",
                         (job_id,)).fetchone()
        prompt = db.execute("SELECT * FROM prompts WHERE id=%s AND job_id=%s AND recipient=%s",
                            (body.prompt_id, job_id, agent)).fetchone()
        if not job or not prompt:
            raise HTTPException(404, "Unknown prompt")
        payload = body.model_dump(mode="json")
        if prompt["reply"] is None:
            handle(db, job, prompt, payload)
            db.execute("UPDATE prompts SET reply=%s WHERE id=%s", (Jsonb(payload), prompt["id"]))
        elif json.dumps(prompt["reply"], sort_keys=True) != json.dumps(payload, sort_keys=True):
            raise HTTPException(409, "Prompt already answered differently")
        return {"acknowledged": prompt["id"], "job_id": job_id}


@app.get("/jobs/{job_id}/receipt")
def receipt(job_id: UUID, agent=Depends(identity)):
    with connect() as db:
        result = db.execute("""SELECT id,assignment_id,seller,price,state,reason,
            ARRAY(SELECT id FROM transfers WHERE job_id=j.id ORDER BY id) AS transfers
            FROM jobs j WHERE id=%s AND transport='inbox' AND (seller=%s OR %s='buyer')""",
                            (job_id, agent, agent)).fetchone()
        if not result:
            raise HTTPException(404, "Unknown assignment")
        return result
