"""Offline managed-login tests using a throwaway issuer key and synthetic accounts."""
import base64
import hashlib
import json
import os
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from backend import cognito
from backend.gateway import app
from backend.main import connect
from backend.registry import provision


@pytest.fixture
def login(monkeypatch):
    if os.getenv("DISPOSABLE_DB") != "yes":
        pytest.skip("Use make test")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subjects = {account: str(uuid4()) for account in cognito.ROLES}
    for name, value in dict(EXCHANGE_MODE="trial", COGNITO_POOL_ID="us-east-1_Test",
                            COGNITO_DOMAIN="https://test.auth.us-east-1.amazoncognito.com",
                            COGNITO_CLIENT_ID="testclient", COGNITO_SUBJECTS=json.dumps(subjects)).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(cognito, "keys", lambda issuer: SimpleNamespace(
        get_signing_key_from_jwt=lambda token: SimpleNamespace(key=key.public_key())))
    with TestClient(app, base_url=cognito.ORIGIN, follow_redirects=False) as api:
        with connect() as db:
            owner = provision(db, "preview", "owner", "owner")
            buyer = provision(db, "preview", "buyer", "buyer")
        cognito.setup()

        def perform(account="preview:owner", **override):
            authorize = api.get("/auth/login")
            query = parse_qs(urlsplit(authorize.headers["location"]).query)
            assert query["prompt"] == ["login"] and query["code_challenge_method"] == ["S256"]
            assert "HttpOnly" in authorize.headers["set-cookie"]
            now = int(time.time())
            claims = dict(iss=cognito.configuration().issuer, aud="testclient", sub=subjects[account],
                          token_use="id", iat=now, auth_time=now, exp=now+300, nonce=query["nonce"][0])

            def exchange(url, data, timeout):
                assert url == cognito.configuration().domain + "/oauth2/token"
                assert data["code"] == "example" and data["redirect_uri"] == cognito.CALLBACK
                expected = hashlib.sha256(data["code_verifier"].encode()).digest()
                assert query["code_challenge"] == [base64.urlsafe_b64encode(expected).decode().rstrip("=")]
                token = jwt.encode(claims | override, key, algorithm="RS256")
                return httpx.Response(200, json={"id_token": token}, request=httpx.Request("POST", url))

            monkeypatch.setattr(httpx, "post", exchange)
            return api.get("/auth/callback", params={"code": "example", "state": query["state"][0]})

        try:
            yield api, perform, owner["token"], buyer["token"]
        finally:
            with connect() as db:
                db.execute("DELETE FROM principals WHERE account=ANY(%s)", (list(subjects),))
                db.execute("DELETE FROM accounts WHERE id=ANY(%s)", (list(subjects),))


def test_managed_login_preserves_agent_auth_and_checks_browser_permissions(login):
    api, perform, owner, buyer = login
    assert api.get("/operations", headers={"Authorization": "Bearer " + owner}).status_code == 403
    assert api.get("/workspace", headers={"Authorization": "Bearer " + buyer, "A2A-Version": "1.0"}).is_success
    for account, role in cognito.ROLES.items():
        response = perform(account)
        assert response.headers["location"] == "/"
        active = api.get("/auth/session").json()["session"]
        assert active["role"] == role and active["account"] == account
        headers = {"Authorization": "Bearer " + active["token"]}
        assert api.get("/operator/overview", headers=headers).is_success == (role == "operator")
        assert api.get("/operations", headers=headers).is_success == (role != "operator")
        assert api.get("/operations").status_code == 401
        assert api.post("/auth/logout", headers={"Origin": "https://other.example"}).status_code == 403
        cookie = api.cookies[cognito.SESSION]
        result = api.post("/auth/logout", headers={"Origin": cognito.ORIGIN})
        assert result.json()["location"].startswith(cognito.configuration().domain + "/logout?")
        assert api.get("/auth/session").json()["session"] is None
        assert api.get("/operations", headers=headers | {"Cookie": cognito.SESSION + "=" + cookie}).status_code == 401


def test_managed_login_rejects_untrusted_or_stale_identity(login):
    api, perform, _, _ = login
    assert api.get("/auth/callback?code=bad&state=wrong").headers["location"] == "/?signin=failed"
    for override in [dict(nonce="bad"), dict(sub=str(uuid4())), dict(aud="wrong"),
                     dict(iss="wrong"), dict(token_use="access"), dict(exp=1),
                     dict(auth_time=int(time.time()) - 301)]:
        assert perform(**override).headers["location"] == "/?signin=failed"
        assert api.get("/auth/session").json()["session"] is None
    perform()
    active = api.get("/auth/session").json()["session"]
    with connect() as db:
        db.execute("UPDATE principals SET revoked=true WHERE account='preview:owner'")
    assert api.get("/operations", headers={"Authorization": "Bearer " + active["token"]}).status_code == 401
    assert api.get("/auth/session").json()["session"] is None
