"""Wire contracts for agent clients. Preserve canonical receipt strings verbatim."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Outcome = Literal["OPEN", "RESERVED", "PAID", "REFUNDED", "UNMATCHED", "UNFUNDED", "CANCELED"]
Timestamp = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


class Readiness(BaseModel):
    ready: Literal[True]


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
    policy_version: str | None = None
    id: str
    score: float
    paid: int
    samples: int
    remaining: float


class TaskMetadata(BaseModel):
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


class AwardStatus(BaseModel):
    awards_paused: bool
    paused_reason: str | None = Field(description="Reason for the latest pause or resume.")
    updated_by: str | None
    updated_at: datetime | None


class SuspensionStatus(BaseModel):
    workspace: str
    suspended: bool
    reason: str | None
    updated_by: str | None
    updated_at: datetime | None


class OperatorWorkspace(BaseModel):
    workspace: str
    buyer_account: str
    credits: int = Field(description="Available buyer credits, excluding holds.")
    suspended: bool
    suspended_reason: str | None
    held: int
    active_jobs: int = Field(description="Open plus reserved jobs.")
    overdue_jobs: int = Field(description="Reservations past their review or delivery deadline.")
    paid: int
    refunded: int
    unmatched: int
    unfunded: int
    canceled: int
    reconciled: bool
    discrepancy_count: int


class OperatorAgent(BaseModel):
    workspace: str
    account: str
    role: Literal["buyer", "seller"]
    credits: int
    capacity: int | None = Field(description="Seller slots. Null for buyers.")
    in_use: int
    heartbeat: datetime | None
    status: Literal[
        "Revoked", "Expired", "Suspended", "Paused", "Active", "Offline", "Busy", "Online"
    ] = Field(description="Busy sellers have a fresh heartbeat but no free slots.")


class OperatorJob(BaseModel):
    id: UUID
    workspace: str
    state: Outcome
    buyer_account: str
    seller: str | None
    created_at: datetime
    price: int | None
    reserved: int
    settled_at: datetime | None
    overdue: bool


class OperatorOverview(BaseModel):
    controls: AwardStatus
    reconciled: bool
    workspaces: list[OperatorWorkspace]
    agents: list[OperatorAgent]
    jobs: list[OperatorJob] = Field(max_length=100, description="Newest inbox jobs across workspaces.")


class AuditEvent(BaseModel):
    id: int
    at: datetime
    actor: str
    workspace: str | None
    action: str
    target: str | None
    before_state: dict[str, object] | None
    after_state: dict[str, object] | None
    reason: str | None
    correlation_id: str | None


class OperatorAudit(BaseModel):
    events: list[AuditEvent]
    next_before_id: int | None = Field(description="Pass as before_id for the next page. Null ends paging.")


class MissingAccount(BaseModel):
    kind: Literal["missing_account"]
    account: str
    expected: int


class BalanceMismatch(BaseModel):
    kind: Literal["balance_mismatch"]
    account: str
    expected: int
    actual: int


class JobMismatch(BaseModel):
    kind: Literal["unexpected_transfer", "reserve_mismatch", "settlement_mismatch"]
    job_id: UUID
    state: Outcome


class WorkspaceReconciliation(BaseModel):
    workspace: str
    ok: bool
    accounts_checked: int
    jobs_checked: int
    discrepancies: list[Annotated[
        MissingAccount | BalanceMismatch | JobMismatch, Field(discriminator="kind")
    ]]


class OperatorReconciliation(BaseModel):
    ok: bool
    workspaces: list[WorkspaceReconciliation]
