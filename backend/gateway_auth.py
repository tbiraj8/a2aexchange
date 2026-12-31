"""Shared gateway request identity and transactional database dependency."""

import os
from secrets import compare_digest
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend import admin_auth, cognito, contract, controls
from backend.exchange import NAMES
from backend.registry import digest


def correlation_id(request: Request) -> str:
    return getattr(request.state, "correlation_id", str(uuid4()))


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
