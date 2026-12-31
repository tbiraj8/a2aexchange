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
from backend.registry import provision, rotate_credential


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


def test_rollout_needs_two_fresh_privileged_confirmations(login, monkeypatch):
    api, perform, _, _ = login
    cognito.main("setup")  # Repeated setup preserves the existing operator.
    cookies = {}
    for account in ("preview:owner", "platform:operator"):
        api.cookies.clear()
        assert perform(account).headers["location"] == "/"
        cookies[account] = api.cookies[cognito.SESSION]

    def confirm(account):
        api.cookies.clear()
        api.cookies.set(cognito.SESSION, cookies[account])
        token = api.get("/auth/session").json()["session"]["token"]
        path = "/operations" if account == "preview:owner" else "/operator/overview"
        assert api.get(path, headers={"Authorization": "Bearer " + token}).is_success

    pending = iter(cookies)
    clock = SimpleNamespace(time=time.time, sleep=lambda _: confirm(next(pending)))
    monkeypatch.setattr(cognito, "time", clock)
    cognito.main("verify")
    # Confirmations from the first run cannot satisfy a later rollout.
    clock.sleep = lambda _: None
    with pytest.raises(SystemExit, match="fresh login"):
        cognito.verify_rollout(attempts=1)


def test_managed_configuration_and_disabled_routes(login, monkeypatch):
    api, _, _, _ = login
    monkeypatch.setenv("COGNITO_SUBJECTS", "{}")
    assert api.get("/auth/login").status_code == 503
    monkeypatch.delenv("COGNITO_SUBJECTS")
    assert api.get("/auth/login").status_code == 503
    monkeypatch.delenv("COGNITO_POOL_ID")
    assert api.get("/auth/login").status_code == 404
    assert api.get("/auth/callback").status_code == 404
    assert api.get("/auth/session").json() == {"managed": False, "session": None}
    with pytest.raises(SystemExit, match="configuration missing"):
        cognito.main("check")


def test_rollout_checks_signing_keys_and_sanitizes_errors(login, monkeypatch):
    checked = []
    monkeypatch.setattr(cognito, "keys", lambda issuer: SimpleNamespace(
        get_signing_keys=lambda: checked.append(issuer)))
    cognito.main("check")
    assert checked == [cognito.configuration().issuer]
    with pytest.raises(SystemExit, match="Expected check"):
        cognito.main("unknown")

    def unavailable(issuer):
        raise jwt.PyJWTError("private details")

    monkeypatch.setattr(cognito, "keys", unavailable)
    with pytest.raises(SystemExit, match="Check Cognito") as failure:
        cognito.main("check")
    assert "private details" not in str(failure.value)


@pytest.mark.parametrize("account", ["platform:operator", "preview:owner"])
def test_admin_activity_renews_idle_only_and_requires_fresh_writes(login, account):
    api, perform, _, _ = login
    perform(account)
    active = api.get("/auth/session").json()["session"]
    assert 1790 <= active["expires"] - time.time() <= 1800
    headers = {"Authorization": "Bearer " + active["token"], "Origin": cognito.ORIGIN}
    if account == "platform:operator":
        read, write, body = "/operator/overview", "/operator/awards", dict(paused=False, reason="test")
    else:
        read, write, body = "/operations", "/operations/limits", dict(per_job=10, daily=100)
    assert api.put(write, headers=headers, json=body).is_success
    with connect() as db:
        db.execute("""UPDATE browser_sessions SET authenticated_at=now()-interval '6 minutes',
                      expires_at=now()+interval '3 minutes' WHERE account=%s""", (account,))
    previous = api.get("/auth/session").json()["session"]["expires"]
    assert api.get(read, headers=headers).is_success
    with connect() as db:
        assert db.execute("SELECT confirmed_at FROM browser_sessions WHERE account=%s",
                          (account,)).fetchone()["confirmed_at"] is None
    for invalid in [{"Origin": cognito.ORIGIN}, headers | {"Origin": "https://other.example"},
                    headers | {"Authorization": "Bearer wrong"}]:
        assert api.post("/auth/session", headers=invalid).status_code in (401, 403)
    assert api.get("/auth/session").json()["session"]["expires"] == previous
    refreshed = api.post("/auth/session", headers=headers).json()["session"]
    assert refreshed["expires"] > previous + 1500
    assert refreshed["token"] == active["token"]
    blocked = api.put(write, headers=headers, json=body)
    assert blocked.status_code == 403 and blocked.headers["X-Exchange-Reauth"] == "required"
    assert api.get(read, headers=headers).is_success
    perform(account)
    assert api.get(read, headers=headers).status_code == 401
    fresh = api.get("/auth/session").json()["session"]
    assert api.put(write, headers={"Authorization": "Bearer " + fresh["token"]}, json=body).is_success


@pytest.mark.parametrize("expired", ["idle", "absolute"])
def test_activity_cannot_revive_idle_or_extend_absolute_deadline(login, expired):
    api, perform, _, _ = login
    perform()
    active = api.get("/auth/session").json()["session"]
    headers = {"Authorization": "Bearer " + active["token"], "Origin": cognito.ORIGIN}
    with connect() as db:
        db.execute("""UPDATE browser_sessions SET authenticated_at=now()-interval '7 hours 59 minutes'
                      WHERE account='preview:owner'""")
    remaining = api.post("/auth/session", headers=headers).json()["session"]["expires"] - time.time()
    assert 50 < remaining <= 60
    with connect() as db:
        if expired == "idle":
            db.execute("UPDATE browser_sessions SET expires_at=now() WHERE account='preview:owner'")
        else:
            db.execute("""UPDATE browser_sessions SET authenticated_at=now()-interval '8 hours'
                          WHERE account='preview:owner'""")
    assert api.post("/auth/session", headers=headers).status_code == 401
    assert api.get("/operations", headers=headers).status_code == 401
    assert api.get("/auth/session").json()["session"] is None


def test_buyer_session_keeps_provider_expiry(login):
    api, perform, _, _ = login
    perform("preview:buyer", exp=int(time.time()) + 90)
    active = api.get("/auth/session").json()["session"]
    headers = {"Authorization": "Bearer " + active["token"], "Origin": cognito.ORIGIN}
    assert active["expires"] <= time.time() + 90
    assert api.post("/auth/session", headers=headers).json()["session"] == active


def test_rotating_operator_key_invalidates_monitoring_and_activity_renewal(login):
    api, perform, _, _ = login
    perform("platform:operator")
    active = api.get("/auth/session").json()["session"]
    headers = {"Authorization": "Bearer " + active["token"], "Origin": cognito.ORIGIN}
    assert api.get("/operator/overview", headers=headers).is_success
    with connect() as db:
        assert rotate_credential(db, "platform", "platform:operator", "operator")
    assert api.get("/auth/session").json()["session"] is None
    assert api.post("/auth/session", headers=headers).status_code == 401
    assert api.get("/operator/overview", headers=headers).status_code == 401


def test_legacy_admin_read_requires_new_login_to_renew(login):
    api, perform, _, _ = login
    perform()
    with connect() as db:
        db.execute("UPDATE browser_sessions SET authenticated_at=NULL WHERE account='preview:owner'")
    session = api.get("/auth/session").json()["session"]
    assert session["reauth_required"]
    headers = {"Authorization": "Bearer " + session["token"], "Origin": cognito.ORIGIN}
    assert api.post("/auth/session", headers=headers).status_code == 401


def test_session_limits_buyer_and_groups_fabricated_cookies(login, monkeypatch):
    api, perform, _, _ = login
    perform("preview:buyer")
    with connect() as db:
        db.execute("DELETE FROM rate_limits")
    monkeypatch.setenv("AGENT_RATE_LIMIT_PER_MINUTE", "1")
    active = api.get("/auth/session").json()["session"]
    assert not active["reauth_required"]
    headers = {"Authorization": "Bearer " + active["token"], "Origin": cognito.ORIGIN}
    assert api.post("/auth/session", headers=headers).status_code == 429
    api.cookies.clear()
    api.cookies.set(cognito.SESSION, "a" * 43)
    assert api.get("/auth/session").json()["session"] is None
    api.cookies.set(cognito.SESSION, "bogus")
    assert api.post("/auth/session", headers=headers).status_code == 429
    assert api.app_state["gateway_pool"].get_stats()["pool_available"] == 1


def test_invalid_cookie_limit_cannot_block_known_renewal_errors_or_logout(login, monkeypatch):
    api, perform, _, _ = login
    perform()
    cookie = api.cookies[cognito.SESSION]
    headers = {"Origin": cognito.ORIGIN}
    with connect() as db:
        db.execute("DELETE FROM rate_limits")
    monkeypatch.setenv("AGENT_RATE_LIMIT_PER_MINUTE", "2")
    api.cookies.clear()
    api.cookies.set(cognito.SESSION, "bogus")
    for status in [200, 200, 429]:
        assert api.get("/auth/session").status_code == status
    for status in [200, 200, 429]:
        assert api.post("/auth/logout", headers=headers).status_code == status
    api.cookies.clear()
    api.cookies.set(cognito.SESSION, cookie)
    assert api.post("/auth/session", headers=headers).status_code == 401
    assert api.get("/auth/session").json()["session"]["role"] == "owner"
    assert api.get("/auth/session").status_code == 429
    assert api.post("/auth/logout", headers=headers).is_success
    with connect() as db:
        assert not db.execute("SELECT 1 FROM browser_sessions WHERE session_hash=%s",
                              (cognito.digest(cookie),)).fetchone()
