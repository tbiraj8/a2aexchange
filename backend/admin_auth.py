"""Trial administrator step-up using an issuer-signed, API-specific assertion."""

import json
import os
import time

import jwt
from fastapi import HTTPException


def require_mfa(account: str, assertion: str | None):
    denied = HTTPException(403, "Recent administrator MFA required")
    if not assertion or len(assertion) > 8192:
        raise denied
    try:
        issuer = os.environ["ADMIN_MFA_ISSUER"]
        audience = os.environ["ADMIN_MFA_AUDIENCE"]
        subjects = json.loads(os.environ["ADMIN_MFA_SUBJECTS"])
        public_key = os.environ["ADMIN_MFA_PUBLIC_KEY"].replace("\\n", "\n")
        if not issuer.startswith("https://") or not audience or not public_key:
            raise ValueError()
        if not isinstance(subjects, dict) or not all(
            isinstance(s, str) and s for s in subjects.values()
        ):
            raise ValueError()
    except (KeyError, ValueError):
        raise HTTPException(503, "Administrator MFA configuration required") from None

    if account not in subjects:
        raise denied
    try:
        claims = jwt.decode(
            assertion, public_key, algorithms=["RS256"], issuer=issuer, audience=audience,
            options={"strict_aud": True, "require": [
                "iss", "aud", "exp", "iat", "sub", "auth_time", "amr",
            ]},
        )
    except (jwt.PyJWTError, TypeError, ValueError, OverflowError):
        raise denied from None
    if (
        claims["sub"] != subjects[account]
        or not isinstance(claims["amr"], list)
        or "mfa" not in claims["amr"]
        or type(claims["auth_time"]) is not int
        or type(claims["iat"]) is not int
        or not time.time() - 300 <= claims["auth_time"] <= claims["iat"]
    ):
        raise denied
