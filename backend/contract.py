"""Gateway version negotiation and safe, backward-compatible error responses."""

import logging
import os
import re
from uuid import uuid4

import psycopg
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

VERSION = "1"
HEADER = "Exchange-Version"
CORRELATION = re.compile(r"[A-Za-z0-9_.-]{1,64}")
STATUS_CODES = {
    400: "bad_request", 401: "authentication_required", 403: "forbidden",
    404: "not_found", 405: "method_not_allowed", 409: "conflict",
    413: "payload_too_large", 415: "unsupported_media_type", 422: "validation_error",
    429: "rate_limited", 500: "internal_error", 503: "unavailable",
}
REASONS = {
    "Request ID already used with different inputs": "request_id_conflict",
    "Prompt already answered differently": "reply_conflict",
    "Prompt closed": "prompt_closed",
    "Only A2A 1.0 is supported": "unsupported_a2a_version",
    "Seller must be online, allowed and have free capacity": "seller_unavailable",
    "New awards paused by operator": "awards_paused",
    "Workspace suspended by operator": "workspace_suspended",
    "Accounting discrepancy detected": "reconciliation_failed",
    "Budget exceeds per-job spending cap": "budget_exceeded",
    "Daily spending cap reached": "daily_limit_reached",
    "Register a buyer first": "buyer_required",
}


class ErrorBody(BaseModel):
    code: str
    detail: str | list[dict]
    retryable: bool
    correlation_id: str


def error(request, status, detail, code=None, headers=None):
    code = code or STATUS_CODES.get(status, "request_failed")
    retryable = status in (429, 503) and code not in ("awards_paused", "reconciliation_failed")
    response = JSONResponse(
        dict(detail=detail, code=code, retryable=retryable,
             correlation_id=request.state.correlation_id),
        status_code=status, headers=headers,
    )
    if status == 401:
        response.headers.setdefault("WWW-Authenticate", "Bearer")
    if retryable:
        response.headers.setdefault("Retry-After", "1")
    return response


def trial():
    return os.getenv("EXCHANGE_MODE", "local") == "trial"


def install(app):
    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error(request, exc.status_code, exc.detail, REASONS.get(exc.detail), exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        # Never echo request bodies, credentials or invoice fields in validation errors.
        issues = [{"loc": item["loc"], "type": item["type"], "msg": item["msg"]}
                  for item in exc.errors()]
        return error(request, 422, issues)

    @app.exception_handler(psycopg.OperationalError)
    @app.exception_handler(psycopg.InterfaceError)
    async def offline(request, exc):
        return error(request, 503, "Database temporarily unavailable", "database_unavailable")

    @app.middleware("http")
    async def negotiate(request: Request, call_next):
        raw = request.headers.get("x-correlation-id", "").strip()
        request.state.correlation_id = raw if CORRELATION.fullmatch(raw) else str(uuid4())
        versions = request.headers.getlist(HEADER)
        if os.getenv("EXCHANGE_MODE", "local") not in {"local", "trial"}:
            response = error(request, 500, "Invalid gateway mode", "configuration_error")
        elif versions and versions != [VERSION]:
            response = error(request, 400, "Supported Exchange-Version is 1", "unsupported_version")
        elif len(request.headers.getlist("authorization")) > 1:
            response = error(request, 400, "Supply exactly one credential", "ambiguous_credentials")
        elif trial() and request.url.scheme != "https":
            response = error(request, 403, "Trial requires HTTPS", "https_required")
        else:
            try:
                response = await call_next(request)
            except Exception as exc:
                # Credentials and document data can appear in exception messages.
                logging.getLogger(__name__).error("Gateway failure %s [%s]",
                                                  type(exc).__name__, request.state.correlation_id)
                response = error(request, 500, "Internal gateway error")
        response.headers[HEADER] = VERSION
        response.headers["X-Correlation-ID"] = request.state.correlation_id
        response.headers.add_vary_header(HEADER)
        if "authorization" in request.headers or response.status_code >= 400:
            response.headers["Cache-Control"] = "no-store"
        return response
