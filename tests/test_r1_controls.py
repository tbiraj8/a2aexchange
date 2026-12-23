import csv
import io
import os
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend import controls, worker
from backend.gateway import app
from backend.main import connect
from backend.registry import provision


def headers(token):
    return {"Authorization": "Bearer " + token, "A2A-Version": "1.0"}


@pytest.fixture
def api():
    if os.getenv("DISPOSABLE_DB") != "yes":
        pytest.skip("Use make test")
    with TestClient(app) as session:
        with connect() as db:
            db.execute("TRUNCATE jobs, audit_events, workspace_controls, rate_limits CASCADE")
            db.execute("UPDATE system_controls SET awards_paused=false, paused_reason=NULL WHERE id=1")
        yield session
        with connect() as db:
            db.execute("TRUNCATE jobs, audit_events, workspace_controls, rate_limits CASCADE")
            db.execute("UPDATE system_controls SET awards_paused=false, paused_reason=NULL WHERE id=1")
            db.execute("DELETE FROM invoices WHERE buyer_account IS NOT NULL")
            db.execute("DELETE FROM principals")
            db.execute("DELETE FROM accounts WHERE id LIKE '%:%'")


def register(api, owner, name, role="seller", **kwargs):
    response = api.post("/registry", headers=owner, json=dict(name=name, role=role, **kwargs))
    assert response.status_code == 201, response.text
    return headers(response.json()["token"])


def setup(api, name="a", daily=100, capacity=2, per_job=10):
    with connect() as db:
        owner = headers(provision(db, name, "owner", "owner")["token"])
        operator = headers(provision(db, "platform", "operator", "operator")["token"])
    buyer = register(api, owner, "buyer", "buyer", daily=daily, per_job=per_job)
    seller = register(api, owner, "fourth", capacity=capacity)
    assert api.post("/heartbeat", headers=seller, json={"quote": 8, "eta": 2}).is_success
    return owner, buyer, seller, operator


def send(api, buyer, budget=10, deadline=30, invoice_id="demo-01", **extra):
    body = dict(
        message=dict(
            role="ROLE_USER",
            messageId=str(uuid4()),
            parts=[dict(data=dict(budget=budget, deadline_seconds=deadline, invoice_id=invoice_id, **extra))],
        ),
        configuration={"returnImmediately": True},
    )
    return api.post("/message:send", headers=buyer, json=body)


def respond(api, seller, account, jid, kind, **fields):
    inbox = api.get(f"/agents/{account}/messages", headers=seller).json()
    prompt = next(p for p in inbox if p["job_id"] == jid)
    return api.post(
        f"/jobs/{jid}/messages",
        headers=seller,
        json=dict(type=kind, prompt_id=prompt["id"], **fields),
    )


def test_redact_and_csv_formula_neutralization():
    cleaned = controls.redact(
        {
            "role": "seller",
            "token": "secret-token",
            "nested": {"token_hash": "abc", "document": "Maple Wire", "ok": True},
            "review_reason": "sensitive note",
        }
    )
    assert cleaned["role"] == "seller"
    assert cleaned["token"] == "[redacted]"
    assert cleaned["nested"] == {"token_hash": "[redacted]", "document": "[redacted]", "ok": True}
    assert cleaned["review_reason"] == "[redacted]"

    csv_text = controls.statement_csv(
        {
            "unit": "simulated_credits",
            "movements": [
                {
                    "id": 1,
                    "job_id": "=SUM(A1:A2)",
                    "at": "2026-12-23T00:00:00+00:00",
                    "phase": "RESERVE",
                    "source": "+cmd",
                    "destination": "@evil",
                    "amount": 7,
                    "signed_buyer_delta": -7,
                    "buyer_balance_after": 93,
                    "job_state": "RESERVED",
                }
            ],
        }
    )
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert rows[1][1] == "'=SUM(A1:A2)"
    assert rows[1][4] == "'+cmd"
    assert rows[1][5] == "'@evil"
    assert rows[1][7] == "-7"
    assert controls._csv_cell(" =1+1") == "' =1+1"
    assert controls._csv_cell("-12") == "-12"


def test_audit_is_append_only_redacted_and_records_owner_actions(api):
    owner, buyer, seller, operator = setup(api)
    assert api.put("/grant", headers=owner, json=dict(per_job=9, daily=50, sellers=["fourth"])).is_success
    assert api.put("/operations/limits", headers=owner, json=dict(per_job=10, daily=50)).is_success
    assert api.post("/registry/a:fourth/pause", headers=owner, json={"reason": "maintenance"}).is_success
    assert api.post("/registry/a:fourth/resume", headers=owner).is_success

    audit = api.get("/operations/audit", headers=owner)
    assert audit.is_success
    assert all(secret not in audit.text for secret in ("token_hash", "Maple Wire", buyer["Authorization"].split()[1]))
    actions = [ev["action"] for ev in audit.json()["events"]]
    assert {"principal.register", "grant.update", "limits.update", "principal.pause", "principal.resume"} <= set(actions)
    assert audit.headers["X-Correlation-ID"]

    event_id = audit.json()["events"][0]["id"]
    with connect() as db:
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            db.execute("UPDATE audit_events SET action='tampered' WHERE id=%s", (event_id,))
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            db.execute("DELETE FROM audit_events WHERE id=%s", (event_id,))

    assert api.get("/operations/audit", headers=buyer).status_code == 403
    assert api.get("/operations/audit", headers=seller).status_code == 403
    assert api.get("/operator/audit", headers=owner).status_code == 403
    assert len(api.get("/operator/audit", headers=operator).json()["events"]) >= len(actions)


def test_global_pause_and_workspace_suspension_stop_awards_but_allow_refunds(api):
    owner, buyer, seller, operator = setup(api)
    jid = send(api, buyer).json()["task"]["id"]
    assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, "a:fourth", jid, "decision", accept=True).is_success

    assert api.put("/operator/awards", headers=owner, json={"paused": True, "reason": "nope"}).status_code == 403
    assert api.put("/operator/awards", headers=operator, json={"paused": True, "reason": "  "}).status_code == 422
    assert api.put("/operator/awards", headers=operator, json={"paused": True, "reason": "Incident drill"}).is_success
    assert send(api, buyer).status_code == 503
    assert api.get("/workspace", headers=buyer).json()["awards_paused"] is True

    with connect() as db:
        db.execute(
            """UPDATE jobs SET created_at=now()-interval '40 seconds',
               deadline_at=now()-interval '1 second', next_action=now() WHERE id=%s""",
            (jid,),
        )
    worker.run_worker(max_iterations=1)
    assert api.get("/workspace", headers=buyer).json()["credits"] == 100

    assert api.put("/operator/awards", headers=operator, json={"paused": False, "reason": "Cleared"}).is_success
    assert api.put(
        "/operator/workspaces/platform/suspension",
        headers=operator,
        json={"suspended": True, "reason": "Wrong target"},
    ).status_code == 404
    assert api.put(
        "/operator/workspaces/a/suspension",
        headers=operator,
        json={"suspended": True, "reason": "Policy review"},
    ).is_success
    assert send(api, buyer).status_code == 403
    assert api.get("/operations", headers=owner).json()["controls"]["workspace_suspended"] is True
    assert api.put(
        "/operator/workspaces/platform/suspension",
        headers=operator,
        json={"suspended": True, "reason": "Wrong target"},
    ).status_code == 404
    assert api.put(
        "/operator/workspaces/a/suspension",
        headers=operator,
        json={"suspended": False, "reason": "Resolved"},
    ).is_success
    assert send(api, buyer).status_code == 200


def test_auditor_is_redacted_readonly_and_cannot_self_promote(api):
    owner, buyer, seller, _ = setup(api)
    assert api.post("/registry", headers=owner, json=dict(name="bad", role="operator")).status_code == 422
    auditor = register(api, owner, "aud", "auditor")
    upload = api.post(
        "/documents",
        headers={**buyer, "Content-Type": "text/plain", "X-Approved-Redacted": "yes"},
        content=b"Private redacted text",
    ).json()["id"]
    jid = send(api, buyer, invoice_id=upload, verification="review").json()["task"]["id"]
    assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, "a:fourth", jid, "decision", accept=True).is_success
    aid = api.get(f"/jobs/{jid}/receipt", headers=seller).json()["assignment_id"]
    assert respond(api, seller, "a:fourth", jid, "ack", assignment_id=aid).is_success
    assert respond(
        api,
        seller,
        "a:fourth",
        jid,
        "delivery",
        assignment_id=aid,
        result={
            "schema_version": "invoice.extract.v1",
            "currency": "USD",
            "vendor": "Maple Wire",
            "invoice_id": "INV-1",
            "total_cents": 100,
        },
    ).is_success

    timeline = api.get(f"/operations/jobs/{jid}", headers=auditor)
    assert timeline.is_success
    assert "review" not in timeline.json()
    assert "Private redacted text" not in timeline.text
    assert api.get("/operations/audit", headers=auditor).is_success
    assert api.get("/operations/reconciliation", headers=auditor).is_success
    assert api.get("/operations/statement", headers=auditor).is_success
    assert api.put("/jobs/" + jid + "/review", headers=auditor, json={"decision": "accept", "reason": "ok"}).status_code == 403
    assert api.post("/registry/a:fourth/pause", headers=auditor).status_code == 403
    assert api.put("/operations/limits", headers=auditor, json={"per_job": 1, "daily": 1}).status_code == 403

    owner_timeline = api.get(f"/operations/jobs/{jid}", headers=owner).json()
    assert owner_timeline["review"]["document"] == "Private redacted text"
    secret_note = "Secret human review comment 123"
    assert api.put(
        f"/jobs/{jid}/review",
        headers=owner,
        json={"decision": "accept", "reason": secret_note},
    ).is_success
    assert secret_note not in api.get("/operations/audit", headers=owner).text


def test_reconciliation_detects_discrepancy_and_blocks_awards(api):
    owner, buyer, seller, operator = setup(api)
    jid = send(api, buyer).json()["task"]["id"]
    assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, "a:fourth", jid, "decision", accept=True).is_success

    with connect() as db:
        db.execute("UPDATE accounts SET credits=credits+1 WHERE id='a:buyer'")

    rec = api.get("/operations/reconciliation", headers=owner).json()
    assert rec["ok"] is False
    assert rec["discrepancies"][0]["kind"] == "balance_mismatch"
    assert api.get("/operator/reconciliation", headers=operator).json()["ok"] is False
    assert api.get("/operations/statement", headers=owner).json()["reconciled"] is False
    assert send(api, buyer).status_code == 503


def test_rate_limit_returns_429_with_retry_after(api, monkeypatch):
    _, buyer, _, _ = setup(api)
    monkeypatch.setenv("AGENT_RATE_LIMIT_PER_MINUTE", "2")
    assert api.get("/directory", headers=buyer).status_code == 200
    assert api.get("/directory", headers=buyer).status_code == 200
    limited = api.get("/directory", headers=buyer)
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1


def test_statement_csv_pagination_activity_and_safe_offer_reasons(api):
    owner, buyer, seller, _ = setup(api)
    jobs = []
    for _ in range(3):
        jid = send(api, buyer, budget=5).json()["task"]["id"]
        assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
        jobs.append(jid)

    meta = api.get(f"/tasks/{jobs[0]}", headers=buyer).json()["metadata"]
    assert meta["offers"] == [{"id": "a:fourth", "quote": 8, "eta": 2}]
    assert meta["offer_reasons"]["a:fourth"] == "Over budget by 3"
    assert "floor" not in meta["offer_reasons"]["a:fourth"].lower()

    act = api.get("/workspace/activity", headers=buyer).json()
    assert act["unmatched"] == 3
    assert act["submitted_24h"] == 3
    assert act["quoted_24h"] == 3

    page1 = api.get("/workspace/jobs", headers=buyer, params={"limit": 2}).json()
    page2 = api.get("/workspace/jobs", headers=buyer, params={"limit": 2, "before_id": page1["next_before_id"]}).json()
    assert len(page1["jobs"]) == 2 and len(page2["jobs"]) == 1
    assert {j["id"] for j in page1["jobs"] + page2["jobs"]} == set(jobs)

    op_page = api.get("/operations/jobs", headers=owner, params={"state": "UNMATCHED", "limit": 2}).json()
    assert len(op_page["jobs"]) == 2 and op_page["next_before_id"] is not None
    assert api.get("/operations/jobs", headers=owner, params={"q": "%"}).json()["jobs"] == []

    stmt = api.get("/operations/statement", headers=owner).json()
    assert stmt["opening_credits"] == 100
    assert stmt["closing_credits"] == 100
    assert stmt["reconciled"] is True
    csv_resp = api.get("/operations/statement", headers=owner, params={"format": "csv"})
    assert csv_resp.is_success
    assert csv_resp.headers["content-type"].startswith("text/csv")
