"""Cognito managed login for the restricted workspace. Tokens stay at the gateway."""

import base64
import hashlib
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlencode
from uuid import UUID

import httpx
import jwt
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from backend import contract, controls
from backend.main import connect
from backend.registry import digest, principal, provision

router = APIRouter(prefix="/auth", include_in_schema=False)
ORIGIN = "https://app.a2aexchange.net"
CALLBACK = ORIGIN + "/api/auth/callback"
FLOW = "__Host-exchange-flow"
SESSION = "__Host-exchange-session"
FRESH_SECONDS = 5 * 60
IDLE_SECONDS = 30 * 60
MAX_SECONDS = 8 * 60 * 60
ADMIN_ROLES = {"owner", "operator"}
ROLES = {"preview:owner": "owner", "platform:operator": "operator", "preview:buyer": "buyer"}


class BrowserSession(BaseModel):
    account: str
    role: str
    reauth_required: bool
    expires: int
    token: str


class SessionStatus(BaseModel):
    managed: bool
    session: BrowserSession | None


@dataclass(frozen=True)
class Settings:
    issuer: str
    domain: str
    client: str
    subjects: dict


def enabled():
    return contract.trial() and bool(os.getenv("COGNITO_POOL_ID"))


def configuration():
    try:
        pool = os.environ["COGNITO_POOL_ID"]
        client = os.environ["COGNITO_CLIENT_ID"]
        domain = os.environ["COGNITO_DOMAIN"]
        subjects = json.loads(os.environ["COGNITO_SUBJECTS"])
        if (not re.fullmatch(r"us-east-1_[A-Za-z0-9]+", pool)
                or not re.fullmatch(r"[a-z0-9]{1,128}", client)
                or not re.fullmatch(r"https://[a-z0-9-]{1,63}\.auth\.us-east-1\.amazoncognito\.com", domain)
                or not isinstance(subjects, dict)
                or not {"preview:owner", "platform:operator"} <= subjects.keys() <= ROLES.keys()
                or not all(isinstance(sub, str) and str(UUID(sub)) == sub for sub in subjects.values())
                or len(set(subjects.values())) != len(subjects)):
            raise ValueError()
        return Settings("https://cognito-idp.us-east-1.amazonaws.com/" + pool, domain, client, subjects)
    except (KeyError, ValueError, TypeError):
        raise HTTPException(503, "Invalid Cognito workspace configuration") from None


@lru_cache(maxsize=2)
def keys(issuer):
    return jwt.PyJWKClient(issuer + "/.well-known/jwks.json", timeout=5, lifespan=300)


def verify(settings, token, nonce):
    key = keys(settings.issuer).get_signing_key_from_jwt(token)
    claims = jwt.decode(
        token, key.key, algorithms=["RS256"], issuer=settings.issuer, audience=settings.client,
        options={"strict_aud": True, "require": [
            "aud", "iss", "exp", "iat", "sub", "token_use", "auth_time", "nonce",
        ]},
    )
    # The dedicated pool requires TOTP for every local user. Cognito ID tokens
    # do not provide the generic MFA provider's amr contract.
    if (claims["token_use"] != "id" or claims["nonce"] != nonce
            or any(type(claims[k]) is not int for k in ("iat", "exp", "auth_time"))
            or not time.time() - FRESH_SECONDS < claims["auth_time"] <= claims["iat"] <= time.time()):
        raise ValueError()
    account = next((a for a, sub in settings.subjects.items() if claims["sub"] == sub), None)
    if not account:
        raise ValueError()
    return account, claims["auth_time"], claims["exp"]


def binding(settings, row):
    return digest(json.dumps([settings.issuer, settings.client, settings.subjects.get(row["account"]),
                              row["role"], row["token_hash"]]))


def limit_unknown(db, request, bucket):
    # Bound storage and avoid using caller-supplied headers or cookies as identities.
    host = request.client.host if request.client else "unknown"
    controls.enforce_rate_limit(db, "anonymous:" + digest(host)[:3], bucket=bucket)


def session_row(db, cookie):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie):
        return None
    return db.execute(
        """SELECT s.account,s.binding,least(s.expires_at,p.expires_at) AS expires_at,
                  s.authenticated_at,p.token_hash,p.role,
                  s.authenticated_at + %s * interval '1 second'>clock_timestamp() AS fresh,
                  s.expires_at>clock_timestamp() AND p.expires_at>clock_timestamp()
                  AND NOT p.revoked AND (s.authenticated_at IS NULL OR
                      s.authenticated_at + %s * interval '1 second'>clock_timestamp()) AS valid
           FROM browser_sessions s JOIN principals p ON p.account=s.account
           WHERE s.session_hash=%s""", (FRESH_SECONDS, MAX_SECONDS, digest(cookie))
    ).fetchone()


def session(db, request, settings, *, renew=False):
    cookie = request.cookies.get(SESSION, "")
    row = session_row(db, cookie)
    if not row:
        limit_unknown(db, request, "invalid-session")
        return None
    if (not row["valid"] or row["account"] not in settings.subjects
            or ROLES[row["account"]] != row["role"] or row["binding"] != binding(settings, row)):
        controls.enforce_rate_limit(db, row["account"], bucket="inactive-session")
        return None
    controls.enforce_rate_limit(db, row["account"])
    token = "browser." + digest("csrf:" + cookie)
    if renew and (not row["authenticated_at"] or not secrets.compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + token).encode()
    )):
        return None
    admin = row["role"] in ADMIN_ROLES
    if admin:
        if renew:
            updated = db.execute(
                """UPDATE browser_sessions SET expires_at=least(
                       authenticated_at + %s * interval '1 second',
                       clock_timestamp() + %s * interval '1 second', p.expires_at)
                   FROM principals p
                   WHERE session_hash=%s AND browser_sessions.expires_at>clock_timestamp()
                     AND browser_sessions.account=p.account AND NOT p.revoked
                     AND p.expires_at>clock_timestamp() AND p.token_hash=%s
                     AND authenticated_at + %s * interval '1 second'>clock_timestamp()
                   RETURNING browser_sessions.expires_at""",
                (MAX_SECONDS, IDLE_SECONDS, digest(cookie), row["token_hash"], MAX_SECONDS),
            ).fetchone()
            if not updated:
                return None
            row["expires_at"] = updated["expires_at"]
        request.state.fresh_admin = bool(row["fresh"])
    return {"account": row["account"], "role": row["role"], "expires": int(row["expires_at"].timestamp()),
            "token": token, "reauth_required": admin and not row["fresh"]}


def authenticate(db, request, credential):
    active = session(db, request, configuration())
    if not active or not secrets.compare_digest(active["token"].encode(), credential.encode()):
        raise HTTPException(401, "Sign in again")
    if (active["role"] in ADMIN_ROLES and request.method not in ("GET", "HEAD", "OPTIONS")
            and not request.state.fresh_admin):
        raise HTTPException(403, "Fresh MFA sign-in required", headers={"X-Exchange-Reauth": "required"})
    request.state.browser_session = digest(request.cookies[SESSION])
    return active["account"]


def redirect(target):
    return RedirectResponse(target, status_code=303, headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
    })


@router.get("/session")
@router.post("/session")
def current(request: Request, response: Response) -> SessionStatus:
    renew = request.method == "POST"
    managed = enabled()
    if renew and (not managed or request.headers.get("origin") != ORIGIN):
        raise HTTPException(403)
    active = None
    if managed and request.cookies.get(SESSION):
        with request.state.gateway_pool.connection() as db:
            active = session(db, request, configuration(), renew=renew)
    if renew and not active:
        raise HTTPException(401, "Sign in again")
    response.headers["Cache-Control"] = "no-store"
    return SessionStatus(managed=managed, session=active)


@router.get("/login")
def login():
    if not enabled():
        raise HTTPException(404)
    settings = configuration()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    response = redirect(settings.domain + "/oauth2/authorize?" + urlencode({
        "response_type": "code", "scope": "openid", "client_id": settings.client,
        "redirect_uri": CALLBACK, "code_challenge_method": "S256", "code_challenge": challenge,
        "state": digest("state:" + verifier), "nonce": digest("nonce:" + verifier), "prompt": "login",
    }))
    response.set_cookie(FLOW, verifier, max_age=600, secure=True, httponly=True, samesite="lax")
    return response


@router.get("/callback")
def callback(request: Request):
    if not enabled():
        raise HTTPException(404)
    settings = configuration()
    response = redirect("/?signin=failed")
    verifier = request.cookies.get(FLOW)
    query = request.query_params
    if (not verifier or not re.fullmatch(r"[A-Za-z0-9_-]{64}", verifier)
            or query.getlist("state") != [digest("state:" + verifier)]
            or len(query.getlist("code")) != 1 or not query["code"]):
        return response
    try:
        result = httpx.post(settings.domain + "/oauth2/token", timeout=8, data={
            "grant_type": "authorization_code", "client_id": settings.client, "code": query["code"],
            "redirect_uri": CALLBACK, "code_verifier": verifier,
        })
        result.raise_for_status()
        account, authenticated, token_expiry = verify(
            settings, result.json()["id_token"], digest("nonce:" + verifier)
        )
        if ROLES[account] in ADMIN_ROLES:
            deadline = authenticated + MAX_SECONDS
            expiry = min(deadline, time.time() + IDLE_SECONDS)
        else:
            deadline = expiry = min(token_expiry, authenticated + FRESH_SECONDS)
        ttl = int(deadline - time.time())
        if ttl <= 0:
            raise ValueError()
        cookie = secrets.token_urlsafe(32)
        with request.state.gateway_pool.connection() as db:
            row = principal(db, account, ROLES[account])
            db.execute("DELETE FROM browser_sessions WHERE expires_at<=clock_timestamp() OR session_hash=%s",
                       (digest(request.cookies.get(SESSION, "")),))
            db.execute("""INSERT INTO browser_sessions(session_hash,account,binding,expires_at,authenticated_at)
                          VALUES (%s,%s,%s,to_timestamp(%s),to_timestamp(%s))""",
                       (digest(cookie), account, binding(settings, row), expiry, authenticated))
            controls.record_audit(db, actor=account, action="cognito.login", workspace=row["workspace"],
                                  target=account, correlation_id=request.state.correlation_id)
        response = redirect("/")
        response.set_cookie(SESSION, cookie, max_age=ttl, secure=True, httponly=True, samesite="lax")
    except (jwt.PyJWTError, httpx.HTTPError, ValueError, KeyError, TypeError, HTTPException, OverflowError):
        pass
    response.delete_cookie(FLOW, secure=True, httponly=True)
    return response


@router.post("/logout")
def logout(request: Request):
    if not enabled() or request.headers.get("origin") != ORIGIN:
        raise HTTPException(403)
    settings = configuration()
    with request.state.gateway_pool.connection() as db:
        cookie = request.cookies.get(SESSION, "")
        row = session_row(db, cookie)
        if row:
            controls.enforce_rate_limit(db, row["account"], bucket="logout")
            db.execute("DELETE FROM browser_sessions WHERE session_hash=%s", (digest(cookie),))
        else:
            limit_unknown(db, request, "invalid-logout")
    target = settings.domain + "/logout?" + urlencode({"client_id": settings.client, "logout_uri": ORIGIN + "/"})
    response = JSONResponse({"location": target}, headers={"Cache-Control": "no-store"})
    for name in (SESSION, FLOW):
        response.delete_cookie(name, secure=True, httponly=True)
    return response


def setup():
    """Provision the initial operator once, without publishing a machine key."""
    configuration()
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtext('platform'))")
        if not db.execute("SELECT 1 FROM principals WHERE account='platform:operator'").fetchone():
            provision(db, "platform", "operator", "operator", hours=168)
            controls.record_audit(db, actor="system", action="principal.register",
                                  workspace="platform", target="platform:operator")
        for account in configuration().subjects:
            principal(db, account, ROLES[account])


def confirm_access(db, request):
    session_hash = getattr(request.state, "browser_session", None)
    if session_hash and getattr(request.state, "fresh_admin", False):
        db.commit()  # End the read-only overview snapshot.
        db.execute("""UPDATE browser_sessions SET confirmed_at=clock_timestamp()
                      WHERE session_hash=%s AND confirmed_at IS NULL""", (session_hash,))


def verify_rollout(*, attempts=150):
    with connect() as db:
        start = db.execute("SELECT clock_timestamp() AS at").fetchone()["at"]
    for _ in range(attempts):
        with connect() as db:
            confirmed = db.execute("""SELECT count(DISTINCT account) AS n FROM browser_sessions
                WHERE account IN ('preview:owner','platform:operator')
                AND confirmed_at >= %s AND expires_at > clock_timestamp()""", (start,)).fetchone()
            if confirmed["n"] == 2:
                return
        time.sleep(2)
    raise SystemExit("Both privileged dashboards must pass a fresh login and access check")


def main(action):
    if not enabled():
        raise SystemExit("Cognito trial configuration missing")
    try:
        settings = configuration()
        if action == "check":
            keys(settings.issuer).get_signing_keys()
        elif action == "setup":
            setup()
        elif action == "verify":
            verify_rollout()
        else:
            raise SystemExit("Expected check, setup or verify")
    except (HTTPException, jwt.PyJWTError):
        raise SystemExit("Check Cognito configuration, connectivity and principal validity") from None


if __name__ == "__main__":
    import sys

    main(sys.argv[1] if len(sys.argv) == 2 else "")
