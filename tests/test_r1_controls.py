import csv
import io
import json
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
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            db.execute("DELETE FROM audit_events WHERE id=%s", (event_id,))

    assert api.get("/operations/audit", headers=buyer).status_code == 403
    assert api.get("/operations/audit", headers=seller).status_code == 403
    assert api.get("/operator/audit", headers=owner).status_code == 403
    assert len(api.get("/operator/audit", headers=operator).json()["events"]) >= len(actions)


def test_audit_cursor_respects_workspace_scope_across_pages(api):
    owner, _, _, operator = setup(api)
    with connect() as db:
        other = headers(provision(db, "b", "owner", "owner")["token"])
    register(api, other, "buyer", "buyer", daily=100, per_job=10)
    register(api, owner, "another")
    events = api.get("/operator/audit", headers=operator).json()["events"]
    assert {event["workspace"] for event in events} == {"a", "b"}
    expected = [event["id"] for event in events if event["workspace"] == "a"]
    for path, auth, workspace in [
        ("/operations/audit", owner, "b"),  # A workspace reader cannot override their scope.
        ("/operator/audit", operator, "a"),
    ]:
        params = {"limit": 2, "workspace": workspace}
        first = api.get(path, headers=auth, params=params).json()
        assert first["next_before_id"] == expected[1]
        second = api.get(path, headers=auth, params={**params, "before_id": expected[1]}).json()
        assert [row["id"] for row in first["events"] + second["events"]] == expected
        assert second["next_before_id"] is None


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

    for actor in (buyer, owner, auditor):
        overview = api.get("/operations", headers=actor).json()
        detail = api.get(f"/operations/jobs/{jid}", headers=actor).json()
        for field in ("agents", "reliability", "transfers", "reconciliation"):
            assert (field in overview) == (actor != buyer)
        assert ("review" in detail) == (actor == owner)
        assert ("bids" in detail) == (actor != buyer)
        if actor == buyer:
            assert len(detail["events"]) == 1
            assert "RESERVE" in detail["events"][0]["message"]
        else:
            assert detail["bids"][0]["counter"] == 7
            assert any("counter" in e["message"] for e in detail["events"])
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
    cursor = op_page["next_before_id"]
    assert len(op_page["jobs"]) == 2 and cursor == op_page["jobs"][-1]["id"]
    older = api.get("/operations/jobs", headers=owner, params={
        "state": "UNMATCHED", "limit": 2, "before_id": cursor,
    }).json()
    assert older["next_before_id"] is None
    assert [j["id"] for j in op_page["jobs"] + older["jobs"]] == list(reversed(jobs))
    assert api.get("/operations/jobs", headers=owner, params={"before_id": str(uuid4())}).status_code == 404
    assert api.get("/operations/jobs", headers=owner, params={"seller": "a:fourth"}).json()["jobs"] == []
    assert api.get("/operations/jobs", headers=owner, params={"q": "%"}).json()["jobs"] == []

    stmt = api.get("/operations/statement", headers=owner).json()
    assert stmt["opening_credits"] == 100
    assert stmt["closing_credits"] == 100
    assert stmt["reconciled"] is True
    csv_resp = api.get("/operations/statement", headers=owner, params={"format": "csv"})
    assert csv_resp.is_success
    assert csv_resp.headers["content-type"].startswith("text/csv")


def assigned_job(api, buyer, seller, **options):
    jid = send(api, buyer, **options).json()["task"]["id"]
    assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, "a:fourth", jid, "decision", accept=True).is_success
    aid = api.get(f"/jobs/{jid}/receipt", headers=seller).json()["assignment_id"]
    assert respond(api, seller, "a:fourth", jid, "ack", assignment_id=aid).is_success
    return jid, aid


def deliver_demo(api, seller, jid, aid):
    return respond(
        api, seller, "a:fourth", jid, "delivery", assignment_id=aid,
        result=dict(schema_version="invoice.extract.v1", currency="USD",
                    vendor="Maple Wire", invoice_id="INV-1001", total_cents=1734),
    )


def test_suspension_closes_input_and_refunds_delivery_and_review_once(api):
    owner, buyer, seller, operator = setup(api)
    upload = api.post(
        "/documents", headers={**buyer, "Content-Type": "text/plain", "X-Approved-Redacted": "yes"},
        content=b"Redacted text",
    ).json()["id"]
    jid, aid = assigned_job(api, buyer, seller, invoice_id=upload, verification="review")
    path = f"/jobs/{jid}/input/{aid}"
    assert api.get(path, headers=seller).is_success
    prompt = api.get("/agents/a:fourth/messages", headers=seller).json()[0]
    review, rid = assigned_job(api, buyer, seller, verification="review")
    assert deliver_demo(api, seller, review, rid).is_success
    assert api.get("/workspace", headers=buyer).json()["held"] == 14
    for suspended in (True, True, False):
        assert api.put("/operator/workspaces/a/suspension", headers=operator,
                       json={"suspended": suspended, "reason": "Incident"}).is_success
        assert api.get(path, headers=seller).status_code == 404
        assert api.post(f"/jobs/{jid}/messages", headers=seller, json=dict(
            type="delivery", prompt_id=prompt["id"], assignment_id=aid, result={}
        )).status_code == 409
        assert api.put(f"/jobs/{review}/review", headers=owner,
                       json={"decision": "accept", "reason": "OK"}).status_code == 409
    for job in (jid, review):
        receipt = api.get(f"/jobs/{job}/receipt", headers=seller).json()
        assert receipt["state"] == "REFUNDED" and len(receipt["transfers"]) == 2
    wallet = api.get("/workspace", headers=buyer).json()
    assert (wallet["credits"], wallet["held"]) == (100, 0)
    assert api.get("/operations/reconciliation", headers=owner).json()["ok"]


def test_routing_and_operations_count_only_evaluated_seller_outcomes(api):
    from backend.routing import history

    owner, buyer, seller, operator = setup(api)
    for decision in ("accept", "reject", "expire"):
        jid, aid = assigned_job(api, buyer, seller, verification="review")
        assert deliver_demo(api, seller, jid, aid).is_success
        if decision == "expire":
            with connect() as db:
                db.execute("UPDATE jobs SET review_until=now(),next_action=now() WHERE id=%s", (jid,))
            worker.run_worker(max_iterations=1)
        else:
            assert api.put(f"/jobs/{jid}/review", headers=owner,
                           json={"decision": decision, "reason": "Compared source"}).is_success

    def check_samples():
        with connect() as db:
            job = db.execute("SELECT * FROM jobs WHERE id=%s", (jid,)).fetchone()
            assert history(db, job) == {"a:fourth": (1, 2)}
        overview = api.get("/operations", headers=owner).json()
        stats = next(a for a in overview["agents"] if a["account"] == "a:fourth")
        assert (stats["settled"], stats["paid"], stats["refunds"]) == (2, 1, 1)
        assert overview["reconciliation"]["ok"]

    check_samples()
    held, _ = assigned_job(api, buyer, seller)
    for suspended in (True, False):
        assert api.put("/operator/workspaces/a/suspension", headers=operator,
                       json={"suspended": suspended, "reason": "Incident"}).is_success
        check_samples()
    receipt = api.get(f"/jobs/{held}/receipt", headers=seller).json()
    assert receipt["state"] == "REFUNDED" and len(receipt["transfers"]) == 2
    assert api.get("/workspace", headers=buyer).json()["credits"] == 93


def test_overdue_review_count_clears_after_refund(api):
    _, buyer, seller, operator = setup(api)
    jid, aid = assigned_job(api, buyer, seller, verification="review")
    assert deliver_demo(api, seller, jid, aid).is_success

    def overdue():
        return api.get("/operator/overview", headers=operator).json()["workspaces"][0]["overdue_jobs"]

    assert overdue() == 0
    with connect() as db:
        db.execute("UPDATE jobs SET review_until=now(), next_action=now() WHERE id=%s", (jid,))
    assert overdue() == 1
    worker.run_worker(max_iterations=1)
    assert overdue() == 0
    assert api.get("/workspace", headers=buyer).json()["credits"] == 100


def test_statement_separates_selected_movements_from_live_wallet(api):
    owner, buyer, seller, _ = setup(api)
    first, second = [assigned_job(api, buyer, seller) for _ in range(2)]
    for jid, aid in (first, second):
        assert deliver_demo(api, seller, jid, aid).is_success
    with connect() as db:
        for day, job in enumerate((first, second), 1):
            db.execute("UPDATE transfers SET at=%s WHERE job_id=%s",
                       (f"2026-01-0{day}T12:00:00Z", job[0]))

    def statement(**filters):
        return api.get("/operations/statement", headers=owner, params=filters).json()

    monday = statement(until="2026-01-01T23:59:59Z")
    assert (monday["opening_credits"], monday["closing_credits"]) == (100, 93)
    assert monday["wallet_closing_credits"] == monday["available_credits"] == 86
    tuesday = statement(since="2026-01-02T00:00:00Z")
    assert (tuesday["opening_credits"], tuesday["closing_credits"]) == (93, 86)
    for data in (monday, tuesday, statement(job_id=second[0])):
        assert data["earned_by_sellers_credits"] == 7
        assert data["closing_credits"] - data["opening_credits"] == -7
        assert data["reconciled"] and len(data["movements"]) == 2


def test_locked_upload_batch_does_not_hide_next_expired_upload(api):
    from backend.documents import PURGE_BATCH_SIZE, purge_due

    setup(api)
    with connect() as db:
        db.execute("""INSERT INTO invoices(id,document,buyer_account,input_hash,purge_at)
                      SELECT 'expired-' || n,'test','a:buyer','hash',
                             now() - interval '1 hour' + n * interval '1 second'
                      FROM generate_series(1,%s) n""", (PURGE_BATCH_SIZE + 1,))
    with connect() as locker, connect() as cleaner:
        locker.execute("""SELECT id FROM invoices WHERE buyer_account='a:buyer'
                          ORDER BY purge_at LIMIT %s FOR UPDATE""", (PURGE_BATCH_SIZE,))
        cleaner.autocommit = True
        cleaner.execute("SET lock_timeout='1s'")
        assert purge_due(cleaner) == 1
        assert cleaner.execute("SELECT document FROM invoices WHERE id=%s",
                               (f"expired-{PURGE_BATCH_SIZE + 1}",)).fetchone()["document"] == ""


def test_stale_request_cannot_reset_newer_rate_window(api, monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setenv("AGENT_RATE_LIMIT_PER_MINUTE", "1")
    with connect() as db:
        future = db.execute("""INSERT INTO rate_limits VALUES
            ('a:buyer','api',date_trunc('minute', now()) + interval '2 minutes',1)
            RETURNING window_start""").fetchone()["window_start"]
        with pytest.raises(HTTPException) as error:
            controls.enforce_rate_limit(db, "a:buyer")
        assert error.value.status_code == 429
        assert db.execute("SELECT window_start,count FROM rate_limits").fetchone() == {
            "window_start": future, "count": 2,
        }


def test_cli_audits_operator_creation_and_rotation_without_credentials(api):
    import subprocess
    import sys
    from backend.registry import digest

    for flags, action in (([], "principal.register"), (["--rotate"], "principal.rotate")):
        token = subprocess.check_output(
            [sys.executable, "-m", "backend.registry", "platform", "--role", "operator", *flags],
            text=True,
        ).strip()
        with connect() as db:
            row = db.execute("SELECT * FROM audit_events ORDER BY id DESC LIMIT 1").fetchone()
        assert row["actor"].startswith("cli:uid:") and row["correlation_id"]
        assert row["action"] == action and row["target"] == "platform:operator"
        assert row["after_state"]["role"] == "operator"
        assert row["after_state"]["hours"] == (24 if flags else 168)
        with connect() as db:
            if not flags:
                db.execute("""UPDATE principals SET revoked=true, heartbeat=now(), paused=true
                           WHERE account='platform:operator'""")
            else:
                result = db.execute("""SELECT NOT revoked AND heartbeat IS NULL AND paused
                    AND expires_at BETWEEN now()+interval '23 hours 59 minutes'
                    AND now()+interval '24 hours' AS valid
                    FROM principals WHERE account='platform:operator'""").fetchone()
                assert result["valid"]
        assert token not in str(row) and digest(token) not in str(row)


def test_accepted_counter_holds_control_locks_until_commit(api):
    from backend.registry import award_permission

    _, buyer, seller, _ = setup(api)
    jid = send(api, buyer).json()["task"]["id"]
    assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
    with connect() as award, connect() as operator:
        job = award.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE", (jid,)).fetchone()
        assert award_permission(award, job, "a:fourth", 7) is None
        operator.autocommit = True
        operator.execute("SET lock_timeout='200ms'")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            operator.execute("UPDATE system_controls SET awards_paused=true WHERE id=1")
        assert not operator.execute(
            "SELECT pg_try_advisory_xact_lock(1, hashtext('a')) AS acquired"
        ).fetchone()["acquired"]
        award.commit()
        operator.execute("UPDATE system_controls SET awards_paused=true WHERE id=1")
    assert respond(api, seller, "a:fourth", jid, "decision", accept=True).is_success
    assert api.get("/workspace", headers=buyer).json()["held"] == 0


def test_concurrent_suspension_audit_records_previous_committed_state(api):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    _, _, _, operator = setup(api)
    barrier = Barrier(2)

    def change(flag):
        barrier.wait(timeout=5)
        return api.put("/operator/workspaces/a/suspension", headers=operator,
                       json={"suspended": flag, "reason": f"operator decision {flag}"})

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(change, (True, False)))
    assert all(result.is_success for result in results)
    with connect() as db:
        first, second = db.execute(
            """SELECT before_state,after_state FROM audit_events
               WHERE action LIKE 'operator.workspace_%' ORDER BY id"""
        ).fetchall()
    assert first["before_state"] == {"suspended": False, "reason": None}
    assert second["before_state"] == first["after_state"]


def test_portal_inventory_and_probe_access_are_scoped_to_owner(api):
    with connect() as db:
        owner = headers(provision(db, "a", "owner", "owner")["token"])
        outsider = headers(provision(db, "b", "owner", "owner")["token"])
    assert api.get("/developer/sellers", headers=owner).json() == {"buyer": None, "sellers": []}
    seller = register(api, owner, "fourth")
    register(api, outsider, "other")
    probe = dict(account="a:fourth", request_id=str(uuid4()), budget=10)
    assert api.post("/developer/probes", headers=owner, json=probe).status_code == 409
    buyer = register(api, owner, "buyer", "buyer")
    auditor = register(api, owner, "audit", "auditor")
    for actor in (buyer, seller, auditor):
        assert api.get("/developer/sellers", headers=actor).status_code == 403
        assert api.post("/developer/probes", headers=actor, json=probe).status_code == 403
    assert api.get("/developer/sellers").status_code == 401
    catalog = api.get("/developer/sellers", headers=owner)
    assert catalog.headers["cache-control"] == "no-store"
    assert catalog.json()["buyer"] == {"account": "a:buyer", "per_job": 10}
    assert [row["account"] for row in catalog.json()["sellers"]] == ["a:fourth"]
    assert catalog.json()["sellers"][0]["online"] is False
    assert "token" not in catalog.text and "floor" not in catalog.text
    assert api.post("/developer/probes", headers=outsider, json=probe).status_code == 404
    assert api.post("/developer/probes", headers=owner, json=probe).status_code == 409
    assert api.post("/developer/probes", headers=owner, json={**probe, "invoice_id": "demo-02"}).status_code == 422


def test_probe_respects_buyer_grant_and_operator_controls(api):
    owner, buyer, seller, operator = setup(api)
    probe = dict(account="a:fourth", request_id=str(uuid4()), budget=10)
    assert api.post("/developer/probes", headers=owner, json={**probe, "budget": 11}).status_code == 403
    assert api.put("/operator/awards", headers=operator, json=dict(paused=True, reason="test")).is_success
    assert api.post("/developer/probes", headers=owner, json=probe).status_code == 503
    assert api.put("/operator/awards", headers=operator, json=dict(paused=False, reason="test")).is_success
    assert api.put("/grant", headers=owner, json=dict(per_job=10, daily=100, sellers=[])).is_success
    assert api.post("/developer/probes", headers=owner, json=probe).status_code == 409
    assert api.get("/workspace", headers=buyer).json()["jobs"] == []


@pytest.mark.parametrize("correct", [True, False])
def test_probe_targets_one_seller_replays_and_reconciles(api, correct):
    from concurrent.futures import ThreadPoolExecutor
    from backend.routing import history

    owner, buyer, seller, _ = setup(api)
    other = register(api, owner, "other")
    assert api.post("/heartbeat", headers=other, json={"quote": 4, "eta": 1}).is_success
    with connect() as db:
        outsider = headers(provision(db, "b", "owner", "owner")["token"])
    probe = dict(account="a:fourth", request_id=str(uuid4()), budget=10)

    def start():
        response = api.post("/developer/probes", headers=owner, json=probe)
        assert response.is_success, response.text
        return response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, replay = list(pool.map(lambda _: start(), range(2)))
    jid = first["id"]
    assert replay["id"] == jid and first["receipt"] is None
    path = f"/developer/probes/{jid}"
    assert api.get(path, headers=outsider).status_code == 404
    assert api.get(path, headers=seller).status_code == 403
    assert api.get("/agents/a:other/messages", headers=other).json() == []
    assert api.post("/developer/probes", headers=owner, json={**probe, "account": "a:other"}).status_code == 409
    assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, "a:fourth", jid, "decision", accept=True).is_success
    assert api.get(path, headers=owner).json()["state"] == "RESERVED"
    aid = api.get(f"/jobs/{jid}/receipt", headers=seller).json()["assignment_id"]
    assert respond(api, seller, "a:fourth", jid, "ack", assignment_id=aid).is_success
    if correct:
        assert deliver_demo(api, seller, jid, aid).is_success
    else:
        assert respond(api, seller, "a:fourth", jid, "delivery", assignment_id=aid, result={}).is_success
    final = api.get(path, headers=owner).json()
    assert final == start()
    assert final["state"] == ("PAID" if correct else "REFUNDED")
    assert [step["status"] for step in final["steps"]] == ["passed"] * 4 + [
        "passed" if correct else "failed"
    ]
    assert final["receipt"] == api.get(f"/jobs/{jid}/receipt", headers=buyer).json()
    assert len(final["receipt"]["transfers"]) == 2
    assert api.get("/workspace", headers=buyer).json()["credits"] == (93 if correct else 100)
    assert api.get("/operations/reconciliation", headers=owner).json()["ok"]
    with connect() as db:
        job = db.execute("SELECT * FROM jobs WHERE id=%s", (jid,)).fetchone()
        assert history(db, job) == {}
        assert db.execute("SELECT count(*) AS n FROM audit_events WHERE action='developer.probe'").fetchone()["n"] == 1
    agents = api.get("/operations", headers=owner).json()["agents"]
    assert next(a for a in agents if a["account"] == "a:fourth")["settled"] == 0
    ordinary = send(api, buyer).json()["task"]["id"]
    assert api.get(f"/developer/probes/{ordinary}", headers=owner).status_code == 404


def test_packaged_api_discovery_and_replay_use_mounted_paths(api):
    from fastapi import FastAPI

    owner, _, _, _ = setup(api)
    from backend.gateway import gateway_lifespan
    packaged = FastAPI(lifespan=gateway_lifespan)
    packaged.mount("/api", app)
    with TestClient(packaged) as client:
        info = client.get("/api/.well-known/marketplace.json").json()
        assert info["agent_card"] == "/api/.well-known/agent-card.json"
        assert client.get(info["agent_card"]).is_success
        spec = client.get(info["openapi"]).json()["paths"]
        send_op = spec["/message:send"]["post"]
        assert "application/a2a+json" in send_op["requestBody"]["content"]
        assert "application/a2a+json" in send_op["responses"]["200"]["content"]
        routes = info["onboarding"]["owner"]
        probe = dict(request_id=str(uuid4()), account="a:fourth", budget=10)
        created = client.post(routes["start_probe"], headers=owner, json=probe)
        assert created.status_code == 201
        location = created.headers["Location"]
        assert location == f"/api/developer/probes/{created.json()['id']}"
        assert created.headers["Retry-After"] == "1"
        replay = client.post(routes["start_probe"], headers=owner, json=probe)
        assert replay.status_code == 200 and replay.headers["Location"] == location
        assert client.get(location, headers=owner).json() == replay.json()
        assert replay.json()["request_id"] == probe["request_id"]
        assert not replay.json()["terminal"]


def test_version_contract_redacts_invalid_input_and_preserves_legacy_detail(api):
    owner, buyer, _, _ = setup(api)
    url = "/developer/sellers"
    old = api.get(url, headers=owner)
    versioned = api.get(url, headers={**owner, "Exchange-Version": "1"})
    assert old.json() == versioned.json()
    assert old.headers["Exchange-Version"] == versioned.headers["Exchange-Version"] == "1"
    unsupported = api.post("/registry", headers={**owner, "Exchange-Version": "2",
                           "X-Correlation-ID": "compat-12"}, json={"name": "extra", "role": "seller"})
    assert unsupported.status_code == 400
    assert unsupported.json()["code"] == "unsupported_version"
    assert unsupported.json()["correlation_id"] == "compat-12"
    assert not unsupported.json()["retryable"]
    invalid = api.post("/registry", headers=owner, json={"name": "secret value", "role": "seller"})
    assert invalid.status_code == 422 and invalid.json()["code"] == "validation_error"
    assert "secret value" not in invalid.text
    assert api.get(url, headers=owner).json() == old.json()
    denied = api.get(url, headers=buyer)
    assert denied.json()["detail"] == "Active workspace permission required"
    assert denied.json()["code"] == "forbidden"
    missing = api.get(url)
    assert missing.headers["WWW-Authenticate"] == "Bearer"
    assert missing.json()["code"] == "authentication_required"
    assert api.get("/ready").json() == {"ready": True}


def test_one_time_seller_claim_is_atomic_paused_and_audited(api):
    from concurrent.futures import ThreadPoolExecutor

    owner, buyer, seller, _ = setup(api)
    for agent in (buyer, seller):
        assert api.post("/invitations", headers=agent, json={"name": "lab"}).status_code == 403
    assert api.post("/invitations", headers=owner, json={"name": "lab", "role": "owner"}).status_code == 422
    issued = api.post("/invitations", headers=owner, json={"name": "lab", "capacity": 2})
    assert issued.status_code == 201 and issued.headers["Cache-Control"] == "no-store"
    token = issued.json()["invitation"]
    assert api.get("/developer/sellers", headers=headers(token)).status_code == 401

    def claim(_):
        return api.post("/invitations/claim", headers=headers(token))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, range(2)))
    assert sorted(r.status_code for r in results) == [201, 401]
    credential = next(r.json() for r in results if r.is_success)
    assert credential["account"] == "a:lab"
    agent = headers(credential["token"])
    assert api.post("/heartbeat", headers=agent, json={"quote": 7, "eta": 2}).is_success
    assert "a:lab" not in api.get("/directory", headers=buyer).text
    assert api.post("/registry/a:lab/resume", headers=owner).is_success
    assert "a:lab" in api.get("/directory", headers=buyer).text
    audit = api.get("/operations/audit", headers=owner).text
    assert "invite.issue" in audit and "invite.claim" in audit
    assert token not in audit and credential["token"] not in audit


def test_expired_and_revoked_invitations_cannot_be_redeemed(api):
    owner, _, _, _ = setup(api)
    with connect() as db:
        other = headers(provision(db, "b", "owner", "owner")["token"])
    for expire in (False, True):
        invitation = api.post("/invitations", headers=owner, json={"name": "lab"}).json()
        path = "/invitations/" + invitation["id"]
        assert api.delete(path, headers=other).status_code == 404
        if expire:
            with connect() as db:
                db.execute("UPDATE seller_invites SET expires_at=now() WHERE id=%s", (invitation["id"],))
        else:
            assert api.delete(path, headers=owner).status_code == 204
        assert api.post("/invitations/claim", headers=headers(invitation["invitation"])).status_code == 401


def test_trial_disables_legacy_tokens_plain_http_and_manual_review(api, monkeypatch):
    owner, buyer, _, _ = setup(api)
    monkeypatch.setenv("EXCHANGE_MODE", "trial")
    monkeypatch.setenv("TOKEN_BUYER", "legacy")
    assert api.get("/workspace", headers=buyer).json()["code"] == "https_required"
    with TestClient(app, base_url="https://testserver") as secure:
        assert secure.get("/workspace", headers=headers("legacy")).status_code == 401
        assert secure.get("/workspace", headers=buyer).is_success
        assert secure.post("/documents", headers=buyer, content=b"text").status_code == 403
        assert secure.post("/registry", headers=owner, json={"name": "lab", "role": "seller"}).status_code == 403
        assert send(secure, buyer, verification="review").status_code == 403
        assert send(secure, buyer, invoice_id="unknown", verification="answer_key").status_code == 403
        discovery = secure.get("/.well-known/marketplace.json").json()
        assert discovery["workspace"]["skills"]["invoice.extract.v1"] == ["answer_key"]
        assert send(secure, buyer, max_attempts=2).status_code == 422
        assert send(secure, buyer).is_success


def test_gateway_failures_are_versioned_and_redacted(api, monkeypatch):
    from psycopg_pool import PoolTimeout

    for exception, status, code in [
        (PoolTimeout, 503, "database_unavailable"),
        (psycopg.OperationalError, 503, "database_unavailable"),
        (RuntimeError, 500, "internal_error"),
    ]:
        def fail(error=exception):
            raise error("private connection string")

        monkeypatch.setattr(api.app_state["gateway_pool"], "connection", fail)
        response = api.get("/ready")
        assert response.status_code == status and response.json()["code"] == code
        assert response.headers["Exchange-Version"] == "1"
        assert response.headers["X-Correlation-ID"] == response.json()["correlation_id"]
        assert "private" not in response.text
        assert response.json()["retryable"] == ("Retry-After" in response.headers) == (status == 503)
    monkeypatch.setenv("EXCHANGE_MODE", "typo")
    assert api.get("/ready").json()["code"] == "configuration_error"


def test_v1_wire_contract_keeps_required_output_fields():
    schema = app.openapi()
    for model, fields in {
        "Credential": "account token",
        "HeartbeatAck": "interval_seconds",
        "AwardPrompt": "id job_id expires_at kind payload",
        "Award": "assignment_id skill credits",
        "MessageAck": "acknowledged job_id",
        "Receipt": "id seller price state transfers unit sha256 assignment_id input_sha256",
        "ErrorBody": "detail code retryable correlation_id",
    }.items():
        assert set(fields.split()) <= set(schema["components"]["schemas"][model]["required"])
    for path, method in [
        ("/message:send", "post"), ("/tasks/{job_id}", "get"),
        ("/heartbeat", "post"), ("/agents/{agent_id}/messages", "get"),
        ("/jobs/{job_id}/messages", "post"), ("/jobs/{job_id}/receipt", "get"),
    ]:
        responses = schema["paths"][path][method]["responses"]
        assert {"200", "401", "422", "503"} <= responses.keys()


def test_layout_history_changes_ranking_without_disclosing_group_to_sellers(api):
    owner, buyer, seller, _ = setup(api)
    assert send(api, buyer, layout_id="not a code").status_code == 422
    jid, aid = assigned_job(api, buyer, seller, layout_id="template_A")
    assert deliver_demo(api, seller, jid, aid).is_success
    assert "template_A" not in api.get(f"/jobs/{jid}/receipt", headers=seller).text
    rival = register(api, owner, "rival")
    assert api.post("/heartbeat", headers=rival, json={"quote": 7, "eta": 2}).is_success

    for group, expected in [("template_A", "a:fourth"), ("template_B", "a:rival"), (None, "a:fourth")]:
        response = send(api, buyer, layout_id=group)
        job = response.json()["task"]["id"]
        original = json.loads(response.request.content)
        original["message"]["parts"][0]["data"]["layout_id"] = "other"
        assert api.post("/message:send", headers=buyer, json=original).status_code == 409
        for account, key, price in [("a:fourth", seller, 8), ("a:rival", rival, 7)]:
            assert "layout_id" not in api.get(f"/agents/{account}/messages", headers=key).text
            assert respond(api, key, account, job, "offer", credits=price, eta=2).is_success
        metadata = api.get(f"/tasks/{job}", headers=buyer).json()["metadata"]
        assert metadata.get("layout_id") == group
        assert all(r["policy_version"] == "quoted-eta-v1" for r in metadata["ranking"])
        samples = {r["id"]: r["samples"] for r in metadata["ranking"]}
        assert samples["a:fourth"] == (0 if group == "template_B" else 1)
        key = seller if expected == "a:fourth" else rival
        prompts = api.get(f"/agents/{expected}/messages", headers=key).json()
        assert any(p["job_id"] == job and p["kind"] == "counter" for p in prompts)


def test_trial_requires_recent_bound_mfa_for_privileged_roles(api, monkeypatch):
    import time
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    owner, buyer, _, operator = setup(api)
    monkeypatch.setenv("EXCHANGE_MODE", "trial")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setenv("ADMIN_MFA_PUBLIC_KEY", key.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode())
    monkeypatch.setenv("ADMIN_MFA_ISSUER", "https://issuer.example")
    monkeypatch.setenv("ADMIN_MFA_AUDIENCE", "exchange-admin")
    monkeypatch.setenv("ADMIN_MFA_SUBJECTS", '{"platform:operator":"user1","a:owner":"user2"}')
    now = int(time.time())
    claims = dict(iss="https://issuer.example", aud="exchange-admin", sub="user1",
                  auth_time=now, amr=["mfa"], iat=now, exp=now + 300)

    def proof(**changes):
        return {"X-Exchange-MFA": jwt.encode(claims | changes, key, algorithm="RS256")}

    with TestClient(app, base_url="https://testserver") as secure:
        endpoint = "/operator/reconciliation"
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        wrong_signature = {"X-Exchange-MFA": jwt.encode(claims, other_key, algorithm="RS256")}
        for extra in ({}, wrong_signature, proof(amr=["pwd"]), proof(auth_time=now-301), proof(sub="user2"),
                      proof(aud="other"), proof(iss="https://other.example"), proof(exp=now-1)):
            assert secure.get(endpoint, headers=operator | extra).status_code == 403
        assert secure.get(endpoint, headers=operator | proof()).is_success
        assert secure.get("/operations", headers=owner).status_code == 403
        assert secure.get("/operations", headers=owner | proof(sub="user2")).is_success
        assert secure.get("/workspace", headers=buyer).is_success
        assert secure.get("/ready").is_success
        for field, value in [("SUBJECTS", "{}"), ("PUBLIC_KEY", "broken"),
                             ("ISSUER", "http://issuer.example"), ("AUDIENCE", " ")]:
            with monkeypatch.context() as bad:
                bad.setenv("ADMIN_MFA_" + field, value)
                assert secure.get("/ready").status_code == 503
        monkeypatch.delenv("ADMIN_MFA_ISSUER")
        assert secure.get(endpoint, headers=operator | proof()).status_code == 503


def test_busy_seller_heartbeat_is_independent_of_offer_eligibility(api):
    from backend.registry import discover, seller_health

    _, buyer, seller, _ = setup(api, capacity=1)
    job = send(api, buyer).json()["task"]["id"]
    assert respond(api, seller, "a:fourth", job, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, "a:fourth", job, "decision", accept=True).is_success
    with connect() as db:
        assert not discover(db, "a")
        assert seller_health(db, "a") == {"eligible": 1, "live": 1, "free": 0}
        db.execute("UPDATE principals SET heartbeat=NULL WHERE account='a:fourth'")
        assert seller_health(db, "a")["live"] == 0
        assert seller_health(db, "a", excluded=["a:fourth"])["eligible"] == 0
        db.execute("UPDATE principals SET paused=true WHERE account='a:fourth'")
        assert seller_health(db, "a")["eligible"] == 0


def test_operator_monitors_assignments_capacity_and_settlement_without_private_data(api):
    owner, buyer, seller, operator = setup(api, capacity=1)
    for headers_ in (owner, buyer, seller):
        assert api.get("/operator/overview", headers=headers_).status_code == 403
    job = send(api, buyer).json()["task"]["id"]
    assert respond(api, seller, "a:fourth", job, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, "a:fourth", job, "decision", accept=True).is_success
    overview = api.get("/operator/overview", headers=operator).json()
    agent = next(a for a in overview["agents"] if a["role"] == "seller")
    assert agent["status"] == "Busy" and agent["in_use"] == agent["capacity"] == 1
    assert overview["jobs"][0]["id"] == job and overview["jobs"][0]["reserved"] == 7
    aid = api.get(f"/jobs/{job}/receipt", headers=seller).json()["assignment_id"]
    assert respond(api, seller, "a:fourth", job, "ack", assignment_id=aid).is_success
    assert deliver_demo(api, seller, job, aid).is_success
    overview = api.get("/operator/overview", headers=operator).json()
    assert overview["workspaces"][0]["paid"] == 1
    assert overview["jobs"][0]["state"] == "PAID" and overview["jobs"][0]["settled_at"]
    assert sum(a["credits"] for a in overview["agents"]) == 100
    assert next(a for a in overview["agents"] if a["role"] == "seller")["status"] == "Online"
    for private in ("token_hash", "invoice_id", "document", "bids", "delivery", "Maple Wire"):
        assert private not in json.dumps(overview)



def test_new_gateway_json_success_responses_have_schemas():
    # Existing gaps only. Remove entries as those routes acquire contracts.
    legacy = {
        "GET /.well-known/agent-card.json 200",
        "GET /.well-known/marketplace.json 200",
        "GET /developer/starters/{language} 200",
        "POST /documents 201",
        "DELETE /documents/{key} 200",
        "PUT /grant 200",
        "GET /jobs/{job_id}/input/{assignment} 200",
        "POST /jobs/{job_id}/processing 200",
        "PUT /jobs/{job_id}/review 200",
        "GET /operations 200",
        "GET /operations/audit 200",
        "GET /operations/jobs 200",
        "GET /operations/jobs/{job_id} 200",
        "PUT /operations/limits 200",
        "PUT /operations/objectives 200",
        "GET /operations/reconciliation 200",
        "GET /operations/statement 200",
        "POST /registry/{account}/{action} 200",
        "GET /seller/workspace 200",
        "GET /workspace 200",
        "GET /workspace/activity 200",
        "GET /workspace/jobs 200",
    }
    missing = {
        f"{method.upper()} {path} {status}"
        for path, operations in app.openapi()["paths"].items()
        for method, operation in operations.items()
        for status, response in operation.get("responses", {}).items()
        for media, body in response.get("content", {}).items()
        if status.startswith("2") and media.endswith("json") and not body.get("schema")
    }
    assert missing == legacy


def test_operator_contract_describes_dashboard_and_controls():
    spec = app.openapi()
    models = spec["components"]["schemas"]
    for method, path, model in [
        ("get", "overview", "OperatorOverview"),
        ("get", "audit", "OperatorAudit"),
        ("get", "reconciliation", "OperatorReconciliation"),
        ("put", "awards", "AwardStatus"),
        ("put", "workspaces/{workspace}/suspension", "SuspensionStatus"),
    ]:
        op = spec["paths"]["/operator/" + path][method]
        assert op["security"] and "Operator only" in op["description"]
        response = op["responses"]["200"]["content"]["application/json"]
        assert response["schema"]["$ref"] == "#/components/schemas/" + model
    assert models["OperatorOverview"]["properties"]["jobs"]["maxItems"] == 100
    for model, fields in {
        "OperatorOverview": "controls reconciled workspaces agents jobs",
        "OperatorWorkspace": "held overdue_jobs canceled discrepancy_count",
        "OperatorAgent": "heartbeat status capacity in_use credits",
        "OperatorJob": "id state reserved price settled_at overdue",
        "OperatorAudit": "events next_before_id",
        "OperatorReconciliation": "ok workspaces",
    }.items():
        assert set(fields.split()) <= set(models[model]["required"])


def test_ready_requires_even_older_migration_records(api):
    with connect() as db:
        name = db.execute("SELECT min(name) AS name FROM migrations").fetchone()["name"]
        db.execute("DELETE FROM migrations WHERE name=%s", (name,))
    try:
        assert api.get("/ready").status_code == 503
    finally:
        with connect() as db:
            db.execute("INSERT INTO migrations VALUES (%s)", (name,))
    assert api.get("/ready").is_success


def wait_for_workspace_waiter(db, holder):
    import time

    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if db.execute("""SELECT 1 FROM pg_locks WHERE locktype='advisory'
                          AND NOT granted AND %s=ANY(pg_blocking_pids(pid))""", (holder,)).fetchone():
            return
        time.sleep(0.01)
    pytest.fail("No blocked workspace lock request")


def test_counter_waits_for_suspension_before_locking_job(api):
    from concurrent.futures import ThreadPoolExecutor

    _, buyer, seller, _ = setup(api)
    jid = send(api, buyer).json()["task"]["id"]
    assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
    with ThreadPoolExecutor() as pool:
        with connect() as operator:
            operator.execute("SELECT pg_advisory_xact_lock(1, hashtext('a'))")
            reply = pool.submit(respond, api, seller, "a:fourth", jid, "decision", accept=True)
            wait_for_workspace_waiter(operator, operator.info.backend_pid)
            operator.execute("SELECT id FROM jobs WHERE id=%s FOR UPDATE NOWAIT", (jid,))
        assert reply.result().is_success


def test_suspension_waits_for_counter_before_locking_job(api, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from threading import Event

    _, buyer, seller, operator = setup(api)
    jid = send(api, buyer).json()["task"]["id"]
    assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
    locked, release = Queue(), Event()
    original = controls.lock_workspace_shared

    def pause(db, workspace):
        original(db, workspace)
        locked.put(db.info.backend_pid)
        assert release.wait(6)

    monkeypatch.setattr(controls, "lock_workspace_shared", pause)
    with ThreadPoolExecutor() as pool:
        reply = pool.submit(respond, api, seller, "a:fourth", jid, "decision", accept=True)
        try:
            holder = locked.get(timeout=3)
            suspension = pool.submit(api.put, "/operator/workspaces/a/suspension", headers=operator,
                                     json={"suspended": True, "reason": "Maintenance"})
            with connect() as observer:
                wait_for_workspace_waiter(observer, holder)
                observer.execute("SELECT id FROM jobs WHERE id=%s FOR UPDATE NOWAIT", (jid,))
        finally:
            release.set()
        assert reply.result().is_success and suspension.result().is_success


def test_gateway_pool_reuses_connections_after_denied_request(api):
    pool = api.app_state["gateway_pool"]
    assert api.get("/ready").is_success
    assert api.get("/workspace").status_code == 401
    assert api.get("/ready").is_success
    assert pool.get_stats()["connections_num"] == 1
    assert pool.get_stats()["pool_available"] == 1


@pytest.mark.parametrize(
    "offset_ms,acknowledged,expected",
    [(-1, False, None), (0, False, 0), (1, False, 0), (-1, True, 1)],
)
def test_suspension_only_removes_unanswered_awards_closed_before_ack_due(
    api, offset_ms, acknowledged, expected
):
    owner, buyer, seller, operator = setup(api)
    jid = send(api, buyer).json()["task"]["id"]
    assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, "a:fourth", jid, "decision", accept=True).is_success
    if acknowledged:
        aid = api.get(f"/jobs/{jid}/receipt", headers=seller).json()["assignment_id"]
        assert respond(api, seller, "a:fourth", jid, "ack", assignment_id=aid).is_success

    for suspended in (True, False):
        assert api.put("/operator/workspaces/a/suspension", headers=operator,
                       json={"suspended": suspended, "reason": "Maintenance"}).is_success
        if suspended:
            # Anchor both timestamps to the same clock to test exact equality.
            with connect() as db:
                db.execute("""UPDATE prompts SET sent_at=now()-interval '5 seconds',
                    replied_at=CASE WHEN replied_at IS NOT NULL THEN now()-interval '4 seconds' END
                    WHERE job_id=%s AND kind='award'""", (jid,))
                db.execute("""UPDATE transfers SET at=now()-interval '3 seconds'
                    + %s * interval '1 millisecond' WHERE job_id=%s AND phase='SETTLE'""",
                           (offset_ms, jid))
        report = api.get("/operations", headers=owner).json()
        groups = report["reliability"]["groups"]
        assert [(g["metric"], g["total"], g["within"]) for g in groups] == (
            [] if expected is None else [("ack", 1, expected)]
        )
        assert len(report["reliability"]["violations"]) == int(expected == 0)
        assert report["reconciliation"]["ok"]
        assert [t["phase"] for t in report["transfers"]] == ["SETTLE", "RESERVE"]
        assert report["activity"]["held"] == 0


def test_registry_cli_rotates_only_existing_named_role(api, capsys, monkeypatch):
    from backend import registry
    from fastapi import HTTPException

    args = ["team", "--role", "auditor", "--name", "reviews"]
    registry.main(args)
    first = capsys.readouterr().out.strip()
    monkeypatch.setenv("MIGRATE_ON_STARTUP", "0")
    with pytest.raises(SystemExit) as error:
        registry.main(["team", "--name", "reviews", "--rotate"])
    assert error.value.code == 2
    denied = capsys.readouterr()
    assert not denied.out and "Unknown principal" in denied.err
    with pytest.raises(HTTPException) as duplicate:
        registry.main(args)
    assert duplicate.value.status_code == 409
    with pytest.raises(ValueError, match="Invalid workspace"):
        registry.main(["bad workspace"])
    with connect() as db:
        db.execute("UPDATE principals SET revoked=true, paused=true WHERE account='team:reviews'")
    registry.main([*args, "--rotate"])
    second = capsys.readouterr().out.strip()
    assert first and second and first != second
    with connect() as db:
        row = registry.principal(db, "team:reviews", "auditor")
        assert row["token_hash"] == registry.digest(second)
        actions = db.execute("""SELECT action,before_state,after_state FROM audit_events
            WHERE target='team:reviews' ORDER BY id""").fetchall()
        assert [event["action"] for event in actions] == ["principal.register", "principal.rotate"]
        assert actions[1]["before_state"] == dict(role="auditor", revoked=True, paused=True)
        assert actions[1]["after_state"] == dict(role="auditor", revoked=False, paused=True, hours=24)


def test_discrepancy_after_offer_blocks_award_without_moving_credits(api):
    owner, buyer, seller, _ = setup(api)
    jid = send(api, buyer).json()["task"]["id"]
    assert respond(api, seller, "a:fourth", jid, "offer", credits=8, eta=2).is_success
    with connect() as db:
        db.execute("UPDATE accounts SET credits=99 WHERE id='a:buyer'")
    assert respond(api, seller, "a:fourth", jid, "decision", accept=True).is_success
    report = api.get("/operations", headers=owner).json()
    assert report["jobs"][0]["state"] == "UNFUNDED" and not report["transfers"]
    assert not report["reconciliation"]["ok"]
    audit = api.get("/operations/audit", headers=owner).json()["events"][0]
    assert audit["action"] == "reconciliation.blocked" and audit["target"] == "a:buyer"


def test_gateway_rejects_missing_directory_or_broken_answer_mount(api, tmp_path, monkeypatch):
    from fastapi import HTTPException
    from backend import policies

    key = tmp_path / "answers.json"
    (tmp_path / "invoices.json").write_bytes((policies.FIXTURES / "invoices.json").read_bytes())
    original = (policies.FIXTURES / "answers.json").read_bytes()
    monkeypatch.setattr(policies, "FIXTURES", tmp_path)
    with pytest.raises(HTTPException, match="Synthetic verification key unavailable"):
        with TestClient(app):
            pytest.fail("Gateway started without a key")
    assert api.get("/ready").status_code == 503
    key.mkdir()
    assert api.get("/ready").status_code == 503
    key.rmdir()
    for content in ("{", "{}", "null", '{"demo-01": {}}'):
        key.write_text(content)
        assert api.get("/ready").status_code == 503
    key.write_bytes(original)
    assert api.get("/ready").json() == {"ready": True}
