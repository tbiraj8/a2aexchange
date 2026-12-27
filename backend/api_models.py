"""Wire contracts for agent clients. Preserve canonical receipt strings verbatim."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Outcome = Literal["OPEN", "RESERVED", "PAID", "REFUNDED", "UNMATCHED", "UNFUNDED", "CANCELED"]
Timestamp = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


class Credential(BaseModel):
    account: str
    token: str = Field(description="Returned only on issuance. Store privately.")


class BuyerGrant(BaseModel):
    account: str
    per_job: int


class Seller(BaseModel):
    account: str
    skill: str
    capacity: int
    paused: bool
    revoked: bool
    expires_at: datetime
    quote: int | None
    eta: int | None
    online: bool
    eligible: bool = Field(description="Passes seller discovery, including capacity and buyer allowlist.")


class Inventory(BaseModel):
    buyer: BuyerGrant | None
    sellers: list[Seller]


class HeartbeatAck(BaseModel):
    interval_seconds: int


class Listing(BaseModel):
    id: str
    skill: str
    quote: int
    eta: int
    capacity: int


class Prompt(BaseModel):
    id: int
    job_id: UUID
    expires_at: datetime


class QuoteRequest(BaseModel):
    skill: str
    deadline: Timestamp


class Counter(BaseModel):
    credits: int


class Award(Counter):
    assignment_id: UUID
    skill: str


class Input(BaseModel):
    assignment_id: UUID
    private_input: bool | None = None
    document: str | None = None
    report_processing: bool | None = None


class QuotePrompt(Prompt):
    kind: Literal["quote.request"]
    payload: QuoteRequest


class CounterPrompt(Prompt):
    kind: Literal["counter"]
    payload: Counter


class AwardPrompt(Prompt):
    kind: Literal["award"]
    payload: Award


class InputPrompt(Prompt):
    kind: Literal["input"]
    payload: Input


InboxItem = Annotated[QuotePrompt | CounterPrompt | AwardPrompt | InputPrompt, Field(discriminator="kind")]


class MessageAck(BaseModel):
    acknowledged: int
    job_id: UUID


class Receipt(BaseModel):
    # Omitting or normalizing fields during serialization would break the digest.
    model_config = ConfigDict(extra="forbid")
    id: UUID
    assignment_id: UUID | None
    seller: str | None
    price: int | None
    state: Outcome
    reason: str | None
    skill: str
    routing: str | None = None
    weights: dict[str, int] | None = None
    verification: str
    review_until: Timestamp | None
    created_at: Timestamp
    deadline_at: Timestamp
    reserved_at: Timestamp | None
    settled_at: Timestamp | None
    transfers: list[int]
    unit: Literal["simulated_credits"]
    pricing_version: str
    verifier_version: str
    input_sha256: str
    sha256: str


class Check(BaseModel):
    name: str
    status: Literal["passed", "failed", "pending"]


class ProbeReport(BaseModel):
    id: UUID
    request_id: UUID
    account: str
    budget: int
    state: Outcome
    stage: str
    reason: str | None
    price: int | None
    deadline_at: datetime
    terminal: bool
    steps: list[Check]
    receipt: Receipt | None


class OfferSummary(BaseModel):
    id: str
    quote: int
    eta: int


class Ranking(BaseModel):
    mean_ms: int | None = None
    id: str
    score: float
    paid: int
    samples: int
    remaining: float


class TaskMetadata(BaseModel):
    attempt_no: int | None = None
    max_attempts: int | None = None
    previous_job: UUID | None = None
    next_job: UUID | None = None
    outcome: Outcome
    seller: str | None
    credits: int | None
    reason: str | None
    deadline: Timestamp | None = None
    stage: str | None = None
    routing: str | None = None
    weights: dict[str, int] | None = None
    verification: str | None = None
    review_until: Timestamp | None = None
    ranking: list[Ranking] | None = None
    next_action: Timestamp | None = None
    offers: list[OfferSummary] | None = None
    offer_reasons: dict[str, str] | None = None
    layout_id: str | None = None
    invoice_id: str | None = None
    budget: int | None = None
    deadline_seconds: int | None = None


class TaskStatus(BaseModel):
    state: Literal[
        "TASK_STATE_SUBMITTED", "TASK_STATE_CANCELED", "TASK_STATE_WORKING",
        "TASK_STATE_COMPLETED", "TASK_STATE_FAILED", "TASK_STATE_REJECTED",
    ]


class InvoiceResult(BaseModel):
    vendor: str
    invoice_id: str
    total_cents: int
    currency: str | None = None
    schema_version: str | None = None


class ResultPart(BaseModel):
    data: InvoiceResult
    mediaType: Literal["application/json"]


class Artifact(BaseModel):
    artifactId: UUID
    parts: list[ResultPart]


class Task(BaseModel):
    id: UUID
    contextId: UUID
    status: TaskStatus
    metadata: TaskMetadata
    artifacts: list[Artifact] | None = None


class Submitted(BaseModel):
    task: Task
