"""One-time seller enrollment. Invitation tokens cannot authenticate agent requests."""

from datetime import datetime
from secrets import token_urlsafe
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.controls import record_audit, workspace_status
from backend.registry import NAME, digest, principal, provision


class Invite(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(pattern=NAME)
    capacity: int = Field(default=1, ge=1, le=100)
    key_hours: int = Field(default=24, ge=1, le=168)
    valid_minutes: int = Field(default=30, ge=1, le=1440)


class Issued(BaseModel):
    id: UUID
    account: str
    expires_at: datetime
    invitation: str


def available(db, workspace):
    db.execute("SELECT pg_advisory_xact_lock_shared(1, hashtext(%s))", (workspace,))
    if workspace_status(db, workspace)["suspended"]:
        raise HTTPException(403, "Workspace suspended by operator")


def issue(db, agent, body, correlation):
    workspace = principal(db, agent, "owner")["workspace"]
    available(db, workspace)
    account = f"{workspace}:{body.name}"
    if db.execute("SELECT 1 FROM accounts WHERE id=%s", (account,)).fetchone():
        raise HTTPException(409, "Account already registered")
    db.execute("""UPDATE seller_invites SET token_hash=NULL, revoked_at=clock_timestamp()
                  WHERE account=%s AND token_hash IS NOT NULL AND expires_at<=clock_timestamp()""",
               (account,))
    token = "invite_" + token_urlsafe(32)
    row = db.execute(
        """INSERT INTO seller_invites (issuer,account,token_hash,capacity,key_hours,expires_at)
           VALUES (%s,%s,%s,%s,%s,clock_timestamp()+%s*interval '1 minute')
           ON CONFLICT DO NOTHING RETURNING id,account,expires_at""",
        (agent, account, digest(token), body.capacity, body.key_hours, body.valid_minutes),
    ).fetchone()
    if not row:
        raise HTTPException(409, "Seller already invited")
    record_audit(db, actor=agent, workspace=workspace, target=account, action="invite.issue",
                 after={"id": str(row["id"]), **body.model_dump()}, correlation_id=correlation)
    return {**row, "invitation": token}


def revoke(db, agent, invitation_id, correlation):
    workspace = principal(db, agent, "owner")["workspace"]
    row = db.execute(
        """UPDATE seller_invites i SET token_hash=NULL, revoked_at=clock_timestamp()
           FROM principals p WHERE i.issuer=p.account AND p.workspace=%s
           AND i.id=%s AND i.token_hash IS NOT NULL RETURNING i.account""",
        (workspace, invitation_id),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Unknown pending invitation")
    record_audit(db, actor=agent, workspace=workspace, target=row["account"],
                 action="invite.revoke", after={"id": str(invitation_id)}, correlation_id=correlation)


def claim(db, token, correlation):
    # Claim and provision atomically. Rollback restores the invitation on failure.
    row = db.execute(
        """UPDATE seller_invites i SET token_hash=NULL, claimed_at=clock_timestamp()
           FROM principals p WHERE i.issuer=p.account AND p.role='owner'
           AND NOT p.revoked AND p.expires_at>clock_timestamp()
           AND i.token_hash=%s AND i.expires_at>clock_timestamp()
           RETURNING i.id,i.account,i.capacity,i.key_hours,p.workspace""",
        (digest(token),),
    ).fetchone()
    if not row:
        raise HTTPException(401, "Active invitation required")
    available(db, row["workspace"])
    name = row["account"].split(":", 1)[1]
    created = provision(db, row["workspace"], name, "seller",
                        capacity=row["capacity"], hours=row["key_hours"])
    db.execute("UPDATE principals SET paused=true WHERE account=%s", (row["account"],))
    record_audit(db, actor=row["account"], workspace=row["workspace"], target=row["account"],
                 action="invite.claim", after={"id": str(row["id"]), "paused": True},
                 correlation_id=correlation)
    return created
