"""Platform operator API. Workspace operations live on the main gateway."""

import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from backend import api_models as wire, cognito, controls, operations
from backend.gateway_auth import correlation_id, get_db, identity
from backend.market import settle
from backend.registry import NAME, principal

router = APIRouter()
OPERATOR_ACCESS = (
    "Operator only. Managed trials require the browser bearer token and its matching session cookie. "
    "Other trials require an operator bearer key and X-Exchange-MFA. "
)


class RequiredReason(BaseModel):
    model_config = ConfigDict(extra="forbid")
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


@router.get(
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


@router.get(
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


@router.get(
    "/operator/reconciliation", response_model=wire.OperatorReconciliation, tags=["Operator"],
    description=OPERATOR_ACCESS + "Check account balances and job transfers, including local-demo. Inspect ok and discrepancies even on HTTP 200. This check does not repair data.",
)
def operator_reconciliation(agent=Depends(identity), db=Depends(get_db)):
    db.rollback()
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    principal(db, agent, "operator")
    return controls.reconcile_all(db)


@router.put(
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


@router.put(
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
