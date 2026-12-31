"""Trial administrator step-up using an issuer-signed, API-specific assertion."""

import json
import os
import re
import time
from urllib.parse import urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from fastapi import HTTPException


def configuration():
    try:
        issuer = os.environ["ADMIN_MFA_ISSUER"]
        audience = os.environ["ADMIN_MFA_AUDIENCE"]
        subjects = json.loads(os.environ["ADMIN_MFA_SUBJECTS"])
        pem = os.environ["ADMIN_MFA_PUBLIC_KEY"].replace("\\n", "\n")
        public_key = load_pem_public_key(pem.encode())
        url = urlsplit(issuer)
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.query or url.fragment or any(c.isspace() for c in issuer)
                or not audience.strip() or not isinstance(public_key, RSAPublicKey)
                or public_key.key_size < 2048):
            raise ValueError()
        if not isinstance(subjects, dict) or not subjects or not all(
            re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}:[A-Za-z][A-Za-z0-9_-]{0,39}", account)
            and isinstance(subject, str) and subject.strip()
            for account, subject in subjects.items()
        ):
            raise ValueError()
        return issuer, audience, subjects, public_key
    except (KeyError, ValueError, TypeError):
        raise HTTPException(503, "Administrator MFA configuration required") from None


def require_mfa(account: str, assertion: str | None):
    denied = HTTPException(403, "Recent administrator MFA required")
    if not assertion or len(assertion) > 8192:
        raise denied
    issuer, audience, subjects, public_key = configuration()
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


if __name__ == "__main__":
    try:
        _, _, subjects, _ = configuration()
        if "preview:owner" not in subjects or "platform:operator" not in subjects:
            raise SystemExit("Map preview:owner and platform:operator before rollout")
    except HTTPException as exc:
        raise SystemExit(exc.detail) from None
