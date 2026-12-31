import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend import worker
from backend.gateway import app
from backend.main import app as demo_app
from backend.main import connect
from backend.registry import provision


def ledger(jid):
    with connect() as db:
        return db.execute("SELECT * FROM transfers WHERE job_id=%s ORDER BY id", (jid,)).fetchall()


def headers(token):
    return {"Authorization": "Bearer " + token, "A2A-Version": "1.0"}


@pytest.fixture
def api():
    if os.getenv("DISPOSABLE_DB") != "yes":
        pytest.skip("Use make test")
    with TestClient(app) as session:
        with connect() as db:
            db.execute("TRUNCATE jobs, rate_limits CASCADE")
        yield session
        with connect() as db:
            db.execute("TRUNCATE jobs, rate_limits CASCADE")
            db.execute("DELETE FROM invoices WHERE buyer_account IS NOT NULL")
            db.execute("DELETE FROM principals")
            db.execute("DELETE FROM accounts WHERE id LIKE '%:%'")


def register(api, owner, name, role="seller", **kwargs):
    response = api.post("/registry", headers=owner, json=dict(name=name, role=role, **kwargs))
    assert response.status_code == 201, response.text
    return headers(response.json()["token"])


def setup(api, name="a", daily=10, capacity=2, per_job=10):
    with connect() as db:
        owner = headers(provision(db, name, "owner", "owner")["token"])
    buyer = register(api, owner, "buyer", "buyer", daily=daily, per_job=per_job)
    seller = register(api, owner, "fourth", capacity=capacity)
    beat(api, seller)
    return owner, buyer, seller


def beat(api, seller):
    assert api.post("/heartbeat", headers=seller, json={"quote": 8, "eta": 2}).is_success


def send(api, buyer, mid=None):
    body = dict(
        message=dict(
            role="ROLE_USER",
            messageId=mid or str(uuid4()),
            parts=[dict(data=dict(budget=10, deadline_seconds=30, invoice_id="demo-01"))],
        ),
        configuration={"returnImmediately": True},
    )
    response = api.post("/message:send", headers=buyer, json=body)
    assert response.is_success, response.text
    return response.json()["task"]["id"]


def respond(api, seller, jid, kind, **fields):
    inbox = api.get("/agents/a:fourth/messages", headers=seller).json()
    prompt = next(p for p in inbox if p["job_id"] == jid)
    return api.post(
        f"/jobs/{jid}/messages",
        headers=seller,
        json=dict(type=kind, prompt_id=prompt["id"], **fields),
    )


def bid(api, buyer, seller):
    jid = send(api, buyer)
    assert respond(api, seller, jid, "offer", credits=8, eta=2).is_success
    return jid


def test_workspace_scopes_retries_reads_and_rotation(api):
    owner, buyer, seller = setup(api)
    other, second, _ = setup(api, "b")
    mid = str(uuid4())
    with ThreadPoolExecutor(2) as pool:
        first, replay = pool.map(lambda _: send(api, buyer, mid), range(2))
    assert first == replay and first != send(api, second, mid)
    for path in [f"/tasks/{first}", f"/jobs/{first}/receipt"]:
        assert api.get(path, headers=second).status_code == 404
    assert api.get("/agents/a:fourth/messages", headers=second).status_code == 403
    assert api.post("/registry/a:fourth/revoke", headers=other).status_code == 404
    assert api.post("/registry/a:buyer/rotate", headers=seller).status_code == 403
    new = api.post("/registry/a:buyer/rotate", headers=owner).json()
    assert api.get("/workspace", headers=buyer).status_code == 401
    workspace = api.get("/workspace", headers=headers(new["token"])).json()
    assert [j["id"] for j in workspace["jobs"]] == [first]
    assert workspace["credits"] == 100


@pytest.mark.parametrize("capacity,daily,loser", [(2, 10, "UNFUNDED"), (1, 100, "UNMATCHED")])
def test_only_one_award_and_refund_restores_allowance(api, capacity, daily, loser):
    owner, buyer, seller = setup(api, daily=daily, capacity=capacity)
    jobs = [bid(api, buyer, seller) for _ in range(2)]
    with ThreadPoolExecutor(2) as pool:
        for response in pool.map(
            lambda jid: respond(api, seller, jid, "decision", accept=True), jobs
        ):
            assert response.is_success, response.text
    snapshot = api.get("/workspace", headers=buyer).json()
    assert (snapshot["credits"], snapshot["held"], snapshot["spent"]) == (93, 7, 7)
    assert {j["state"] for j in snapshot["jobs"]} == {"RESERVED", loser}
    jid = next(j["id"] for j in snapshot["jobs"] if j["state"] == "RESERVED")
    assert sum(len(ledger(i)) for i in jobs) == 1
    with TestClient(demo_app) as demo:
        assert demo.get("/jobs", params={"before_id": jid}).status_code == 404
        assert demo.get("/ledger", params={"job_id": jid, "after_id": 1}).json() == []
        demo_snapshot = demo.get("/snapshot", params={"limit": 1, "event_limit": 1}).json()
        assert (demo_snapshot["jobs"], demo_snapshot["ledger"], demo_snapshot["events"]) == (
            [],
            [],
            [],
        )
        assert demo.get(f"/jobs/{jid}/events").text == ""
    assert api.post("/registry/a:buyer/pause", headers=owner).is_success
    with connect() as db:
        db.execute(
            """UPDATE jobs SET created_at=now()-interval '40 seconds',
            deadline_at=now()-interval '1 second',next_action=now() WHERE id=%s""",
            (jid,),
        )
    worker.run_worker(max_iterations=1)
    snapshot = api.get("/workspace", headers=buyer).json()
    assert (snapshot["credits"], snapshot["held"], snapshot["spent"]) == (100, 0, 0)
    assert ledger(jid)[-1]["destination"] == "a:buyer"


@pytest.mark.parametrize("action", ["pause", "revoke", "expired", "cap"])
def test_grant_rechecked_before_reservation(api, action):
    owner, buyer, seller = setup(api, per_job=10)
    jid = bid(api, buyer, seller)
    if action == "expired":
        with connect() as db:
            db.execute("UPDATE principals SET expires_at=now() WHERE account='a:buyer'")
    elif action == "cap":
        assert api.put("/grant", headers=owner, json=dict(per_job=6, daily=10, sellers=None)).is_success
    else:
        assert api.post("/registry/a:buyer/" + action, headers=owner).is_success
    assert respond(api, seller, jid, "decision", accept=True).is_success
    assert not ledger(jid)
    with connect() as db:
        assert (
            db.execute("SELECT state FROM jobs WHERE id=%s", (jid,)).fetchone()["state"]
            == "UNFUNDED"
        )


def test_intake_blocks_paused_over_cap_and_exhausted_daily_buyers(api):
    owner, buyer, seller = setup(api)

    def submit_job(budget=10, mid=None):
        body = dict(
            message=dict(
                role="ROLE_USER",
                messageId=mid or str(uuid4()),
                parts=[dict(data=dict(budget=budget, deadline_seconds=30, invoice_id="demo-01"))],
            ),
            configuration={"returnImmediately": True},
        )
        return api.post("/message:send", headers=buyer, json=body)

    assert api.post("/registry/a:buyer/pause", headers=owner).is_success
    assert submit_job().status_code == 403
    assert api.get("/agents/a:fourth/messages", headers=seller).json() == []
    assert api.post("/registry/a:buyer/resume", headers=owner).is_success

    assert api.put("/grant", headers=owner, json=dict(per_job=6, daily=7, sellers=None)).is_success
    assert submit_job(budget=10).status_code == 403
    assert api.get("/agents/a:fourth/messages", headers=seller).json() == []
    assert api.put("/grant", headers=owner, json=dict(per_job=10, daily=10, sellers=None)).is_success

    # Lower the daily allowance to the reserved amount after award.
    mid = str(uuid4())
    first = submit_job(budget=10, mid=mid)
    assert first.status_code == 200, first.text
    jid = first.json()["task"]["id"]
    assert respond(api, seller, jid, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, jid, "decision", accept=True).is_success
    assert api.put("/grant", headers=owner, json=dict(per_job=7, daily=7, sellers=None)).is_success
    pending = [
        (p["id"], p["job_id"], p["kind"])
        for p in api.get("/agents/a:fourth/messages", headers=seller).json()
    ]
    assert pending and all(job_id == jid and kind == "award" for _, job_id, kind in pending)
    # Idempotent replay still succeeds after daily cap is exhausted without new prompts.
    assert submit_job(budget=10, mid=mid).status_code == 200
    assert [
        (p["id"], p["job_id"], p["kind"])
        for p in api.get("/agents/a:fourth/messages", headers=seller).json()
    ] == pending
    # A new job is rejected before inviting sellers while preserving the active award.
    rejected = submit_job(budget=7)
    assert rejected.status_code == 403
    assert rejected.json()["detail"] == "Daily spending cap reached"
    assert [
        (p["id"], p["job_id"], p["kind"])
        for p in api.get("/agents/a:fourth/messages", headers=seller).json()
    ] == pending


def test_workspace_reuses_single_db_connection_per_request(api, monkeypatch):
    pool = api.app_state["gateway_pool"]
    _, buyer, seller = setup(api)
    calls = 0
    real_connect = pool.connection

    def counting_connect():
        nonlocal calls
        calls += 1
        return real_connect()

    monkeypatch.setattr(pool, "connection", counting_connect)

    calls = 0
    assert api.get("/workspace", headers=buyer).is_success
    assert calls == 1

    calls = 0
    assert api.get("/seller/workspace", headers=seller).is_success
    assert calls == 1

    calls = 0
    body = dict(
        message=dict(
            role="ROLE_USER",
            messageId=str(uuid4()),
            parts=[dict(data=dict(budget=10, deadline_seconds=30, invoice_id="demo-01"))],
        ),
        configuration={"returnImmediately": True},
    )
    assert api.post("/message:send", headers=buyer, json=body).is_success
    assert calls == 1


def test_suspended_stale_or_incompatible_sellers_do_not_receive_work(api):
    owner, buyer, seller = setup(api)
    beat(api, register(api, owner, "other", skill="another.skill"))
    for i in range(3):
        beat(api, register(api, owner, f"new{i}"))
    assert len(api.get("/directory", headers=buyer).json()) == 4
    assert api.post("/registry/a:fourth/pause", headers=owner).is_success
    beat(api, seller)
    with connect() as db:
        db.execute(
            "UPDATE principals SET heartbeat=now()-interval '61 seconds' WHERE account LIKE 'a:new%'"
        )
    assert api.get("/directory", headers=buyer).json() == []
    jid = send(api, buyer)
    assert api.get("/tasks/" + jid, headers=buyer).json()["metadata"]["outcome"] == "UNMATCHED"
    assert api.get("/agents/a:fourth/messages", headers=seller).json() == []
    assert api.post("/registry/a:fourth/resume", headers=owner).is_success
    assert len(api.get("/directory", headers=buyer).json()) == 1


def test_all_counters_declined_move_no_credits(api):
    _, buyer, seller = setup(api)
    jid = bid(api, buyer, seller)
    assert respond(api, seller, jid, "decision", accept=False).is_success
    assert api.get("/tasks/" + jid, headers=buyer).json()["metadata"]["outcome"] == "UNMATCHED"
    assert not ledger(jid)


def test_allowlist_hides_seller_and_blocks_inflight_award(api):
    from backend.main import snapshot, get_job
    from fastapi import HTTPException

    owner, buyer, seller = setup(api)
    jid = bid(api, buyer, seller)
    assert api.put("/grant", headers=owner, json=dict(per_job=10, daily=50, sellers=[])).is_success
    assert api.get("/directory", headers=buyer).json() == []
    assert respond(api, seller, jid, "decision", accept=True).is_success
    assert api.get("/tasks/" + jid, headers=buyer).json()["metadata"]["outcome"] == "UNMATCHED"
    assert not snapshot()["jobs"]
    with pytest.raises(HTTPException):
        get_job(jid)


def test_poison_job_cannot_block_an_overdue_refund(api, monkeypatch):
    from backend import exchange

    _, buyer, seller = setup(api, daily=100)
    jobs = []
    for _ in range(2):
        jid = bid(api, buyer, seller)
        assert respond(api, seller, jid, "decision", accept=True).is_success
        jobs.append(jid)
    with connect() as db:
        for index, jid in enumerate(jobs):
            db.execute(
                """UPDATE jobs SET created_at=now()-interval '40 seconds',
                deadline_at=now()-interval '1 second',next_action=now()-%s*interval '1 second'
                WHERE id=%s""",
                (2 - index, jid),
            )
    original = exchange.timeout

    def timeout(db, job):
        if str(job["id"]) == jobs[0]:
            raise RuntimeError("stuck job")
        return original(db, job)

    monkeypatch.setattr(exchange, "timeout", timeout)
    worker.run_worker(poll_interval=5, max_iterations=2)
    assert api.get("/workspace", headers=buyer).json()["held"] == 7
    monkeypatch.setattr(exchange, "timeout", original)
    worker.run_worker(max_iterations=1)
    snapshot = api.get("/workspace", headers=buyer).json()
    assert (snapshot["credits"], snapshot["held"], snapshot["spent"]) == (100, 0, 0)


def test_cancel_is_idempotent_and_removes_invitations(api):
    _, buyer, seller = setup(api)
    _, other, _ = setup(api, "b")
    mid = str(uuid4())
    jid = send(api, buyer, mid)
    path = f"/tasks/{jid}/cancel"
    assert api.post(path, headers=other).status_code == 404
    assert api.post(path, headers=seller).status_code == 403
    for _ in range(2):
        assert api.post(path, headers=buyer).json()["status"]["state"] == "TASK_STATE_CANCELED"
    assert send(api, buyer, mid) == jid
    assert not api.get("/agents/a:fourth/messages", headers=seller).json()
    assert not ledger(jid)
    assert send(api, buyer) != jid
    with connect() as db:
        rows = db.execute(
            "SELECT * FROM audit_events WHERE action='task.cancel' AND target=%s", (jid,)
        ).fetchall()
        assert len(rows) == 1
        assert rows[0]["actor"] == "a:buyer" and rows[0]["workspace"] == "a"
        assert rows[0]["correlation_id"] and rows[0]["after_state"] == {"state": "CANCELED"}
        assert (
            db.execute(
                "SELECT count(*) AS n FROM events WHERE job_id=%s AND message LIKE 'Canceled%%'",
                (jid,),
            ).fetchone()["n"]
            == 1
        )


def test_cancel_races_seller_acceptance(api):
    _, buyer, seller = setup(api)
    jid = bid(api, buyer, seller)
    (prompt,) = api.get("/agents/a:fourth/messages", headers=seller).json()
    with ThreadPoolExecutor(2) as pool:
        cancel = pool.submit(api.post, f"/tasks/{jid}/cancel", headers=buyer)
        award = pool.submit(
            api.post,
            f"/jobs/{jid}/messages",
            headers=seller,
            json=dict(type="decision", accept=True, prompt_id=prompt["id"]),
        )
    assert sorted([cancel.result().status_code, award.result().status_code]) == [200, 409]
    snapshot = api.get("/workspace", headers=buyer).json()
    if cancel.result().is_success:
        assert snapshot["jobs"][0]["state"] == "CANCELED"
        assert snapshot["credits"] == 100 and not ledger(jid)
    else:
        assert snapshot["jobs"][0]["state"] == "RESERVED"
        assert snapshot["credits"] == 93 and len(ledger(jid)) == 1


@pytest.mark.parametrize(
    "override,field",
    [
        ({"total_cents": 1735}, "total_cents"),
        ({"vendor": "Another company"}, "vendor"),
        ({"currency": "EUR"}, "currency"),
        ({"schema_version": "invoice.extract.v2"}, "schema_version"),
        ({"extra": "unknown"}, "schema"),
        ({"total_cents": True}, "total_cents"),
    ],
)
def test_seller_workspace_explains_rejection_without_disclosing_answer(api, override, field):
    _, buyer, seller = setup(api)
    jid = bid(api, buyer, seller)
    assert respond(api, seller, jid, "decision", accept=True).is_success
    summary = api.get("/seller/workspace", headers=seller).json()
    assert summary["prompts"][0]["kind"] == "award"
    assert summary["jobs"][0]["state"] == "RESERVED"
    receipt = api.get(f"/jobs/{jid}/receipt", headers=seller).json()
    assignment = receipt["assignment_id"]
    assert respond(api, seller, jid, "ack", assignment_id=assignment).is_success
    assert respond(
        api,
        seller,
        jid,
        "delivery",
        assignment_id=assignment,
        result=dict(
            dict(
                invoice_id="INV-1001",
                vendor="Maple Wire",
                total_cents=1734,
                currency="USD",
                schema_version="invoice.extract.v1",
            ),
            **override,
        ),
    ).is_success
    response = api.get("/seller/workspace", headers=seller)
    job = response.json()["jobs"][0]
    assert job["failed_fields"] == [field]
    assert job["state"] == "REFUNDED" and len(job["transfers"]) == 2
    assert response.json()["credits"] == 0
    assert all(x not in response.text for x in ("Maple Wire", "INV-1001", "expected", "actual"))
    assert api.get("/seller/workspace", headers=buyer).status_code == 403


def test_receipt_digest_matches_redacted_terms_and_is_stable(api):
    import json
    import hashlib

    _, buyer, seller = setup(api)
    jid = bid(api, buyer, seller)
    assert respond(api, seller, jid, "decision", accept=True).is_success
    path = f"/jobs/{jid}/receipt"
    receipt = api.get(path, headers=buyer).json()
    seller_receipt = api.get(path, headers=seller).json()
    assert "routing" not in seller_receipt and "weights" not in seller_receipt
    assert receipt["routing"] == "best_value"
    assert seller_receipt == api.get(path, headers=seller).json()
    seller_digest = seller_receipt.pop("sha256")
    assert seller_digest == hashlib.sha256(json.dumps(
        seller_receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()).hexdigest()
    assert receipt["unit"] == "simulated_credits"
    assert receipt["price"] == 7 and receipt["verifier_version"] == "usd.v1"
    digest = receipt.pop("sha256")
    canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert digest == hashlib.sha256(canonical.encode()).hexdigest()
    assert "document" not in receipt and "Maple Wire" not in canonical


def test_activity_tracks_handoffs_and_refund_lag_for_this_buyer_only(api):
    _, buyer, seller = setup(api)
    _, other, _ = setup(api, "b")
    path = "/workspace/activity"
    assert api.get(path).status_code == 401
    assert api.get(path, headers=seller).status_code == 403
    empty = api.get(path, headers=other).json()
    assert empty["settlement_p95_ms"] is None and empty["refund_due"] == 0
    jid = send(api, buyer)

    def stage(expected):
        metadata = api.get(f"/tasks/{jid}", headers=buyer).json()["metadata"]
        assert metadata["stage"] == expected
        report = api.get(path, headers=buyer).json()
        if expected != "closed":
            assert report[expected] == 1 and metadata["next_action"]
        else:
            assert metadata["next_action"] is None
        assert api.get(path, headers=other).json() == empty
        return report

    stage("quotes")
    assert respond(api, seller, jid, "offer", credits=8, eta=2).is_success
    stage("counter")
    assert respond(api, seller, jid, "decision", accept=True).is_success
    assert stage("acknowledgement")["held"] == 7
    assignment = api.get(f"/jobs/{jid}/receipt", headers=seller).json()["assignment_id"]
    assert respond(api, seller, jid, "ack", assignment_id=assignment).is_success
    stage("delivery")
    with connect() as db:
        db.execute(
            """UPDATE jobs SET created_at=now()-interval '40 seconds',
               deadline_at=now()-interval '3 seconds',next_action=now()-interval '3 seconds'
               WHERE id=%s""", (jid,)
        )
    due = stage("refund_due")
    assert due["held"] == 7
    assert due["refund_samples"] == 1 and due["refunds_within_2s"] == 0
    worker.run_worker(max_iterations=1)
    report = stage("closed")
    assert report["held"] == report["paid"] == report["refund_due"] == 0
    assert report["refunded"] == report["expired"] == 1
    assert report["refund_samples"] == 1 and report["refunds_within_2s"] == 0
    assert report["expiry_refund_p95_ms"] >= 3000
    assert report["settlement_p95_ms"] >= 40000
    assert len(ledger(jid)) == 2


def test_operations_roles_isolation_progress_and_metrics(api):
    owner, buyer, seller = setup(api)
    other, _, _ = setup(api, "b")
    assert api.get("/operations", headers=seller).status_code == 403
    assert api.get("/operations").status_code == 401
    assert api.get("/operations", headers=other).json()["jobs"] == []
    jid = bid(api, buyer, seller)
    assert respond(api, seller, jid, "decision", accept=True).is_success
    path = f"/operations/jobs/{jid}"
    assert api.get(path, headers=other).status_code == 404
    assert api.get(path, headers=seller).status_code == 403
    assignment = api.get(f"/jobs/{jid}/receipt", headers=seller).json()["assignment_id"]
    progress = f"/jobs/{jid}/processing"
    data = {"assignment_id": assignment}
    assert api.post(progress, headers=buyer, json=data).status_code == 404
    assert api.post(progress, headers=seller, json=data).status_code == 409
    assert respond(api, seller, jid, "ack", **data).is_success
    assert api.post(progress, headers=seller, json={"assignment_id": str(uuid4())}).status_code == 404
    first = api.post(progress, headers=seller, json=data)
    assert first.is_success and first.json() == api.post(progress, headers=seller, json=data).json()
    assert api.get("/operations", headers=owner).json()["jobs"][0]["stage"] == "processing"
    assert respond(api, seller, jid, "delivery", result={}, **data).is_success
    summary = api.get("/operations", headers=buyer).json()
    assert summary["jobs"][0]["id"] == jid
    assert not {"agents", "reliability", "transfers"} & summary.keys()
    history = api.get(path, headers=buyer).json()
    assert history["state"] == "REFUNDED" and "bids" not in history
    assert [e["message"] for e in history["events"]] == ["RESERVE · 7 cr", "SETTLE · 7 cr"]
    offers = api.get(f"/tasks/{jid}", headers=buyer).json()["metadata"]["offers"]
    assert offers == [{"id": "a:fourth", "quote": 8, "eta": 2}]
    receipt = api.get(f"/jobs/{jid}/receipt", headers=buyer).json()
    assert receipt["transfers"] == [e["id"] for e in history["events"]]
    timeline = api.get(path, headers=owner).json()
    assert timeline["state"] == "REFUNDED"
    assert sum("processing" in e["message"] for e in timeline["events"]) == 1
    assert timeline["bids"][0]["counter"] == 7
    result = api.get("/operations", headers=owner)
    assert all(t not in result.text for t in ("token_hash", "Maple Wire", "INV-1001", "payload"))
    report = result.json()
    assert len(report["transfers"]) == 2
    stats = report["agents"][1]
    assert stats["refunds"] == stats["settled"] == 1
    assert stats["timeouts"] == stats["paid"] == 0
    assert stats["p50"] == stats["p95"] and stats["p50"] > 0
    assert api.get("/operations", headers=other).json()["transfers"] == []


def test_spending_limits_reject_inverted_caps_and_allow_equality(api):
    owner, buyer, _ = setup(api)
    invalid = dict(per_job=12, daily=11)
    registration = dict(name="another", role="buyer", **invalid)
    assert api.post("/registry", headers=owner, json=registration).status_code == 422
    for path, extra in [("/grant", {"sellers": None}), ("/operations/limits", {})]:
        assert api.put(path, headers=owner, json={**invalid, **extra}).status_code == 422
        current = api.get("/workspace", headers=buyer).json()
        assert current["per_job"] == current["daily"] == 10
        valid = dict(per_job=10, daily=10, **extra)
        assert api.put(path, headers=owner, json=valid).is_success


def test_owner_changes_preserve_allowlist_and_historical_slo_targets(api):
    owner, buyer, seller = setup(api)
    assert api.put("/grant", headers=owner, json=dict(per_job=10,daily=10,sellers=["fourth"])).is_success
    for url, body in [
        ("/operations/limits", dict(per_job=11, daily=22)),
        ("/operations/objectives", dict(ack_ms=100, refund_ms=250, target_pct=95)),
    ]:
        assert api.put(url, headers=buyer, json=body).status_code == 403
        assert api.put(url, headers=owner, json=body).is_success
    with connect() as db:
        assert db.execute("SELECT allowed_sellers FROM principals WHERE account='a:buyer'").fetchone()["allowed_sellers"] == ["a:fourth"]
    jid = bid(api, buyer, seller)
    assert respond(api, seller, jid, "decision", accept=True).is_success
    assert api.put("/operations/objectives", headers=owner,
                   json=dict(ack_ms=3000, refund_ms=9000, target_pct=99)).is_success
    with connect() as db:
        db.execute("UPDATE prompts SET sent_at=now()-interval '5 seconds' WHERE job_id=%s AND kind='award'", (jid,))
        db.execute("""UPDATE jobs SET created_at=now()-interval '35 seconds',
            deadline_at=now()-interval '1 second',next_action=now()-interval '1 second'
            WHERE id=%s""", (jid,))
    report = api.get("/operations", headers=owner).json()
    assert report["grant"]["ack_ms"] == 3000
    missed = report["reliability"]["violations"]
    assert {(m["metric"], m["limit_ms"], m["target_pct"]) for m in missed} == {
        ("ack",100,95), ("refund",250,95)
    }
    worker.run_worker(max_iterations=1)
    report = api.get("/operations", headers=owner).json()
    assert len(report["reliability"]["violations"]) == 2
    assert report["agents"][1]["timeouts"] == 1


def policy_order(api, buyer, mid, **options):
    data = dict(budget=10, deadline_seconds=30, invoice_id="demo-01")
    data.update(options)
    return api.post("/message:send", headers=buyer, json=dict(
        message=dict(role="ROLE_USER", messageId=mid, parts=[dict(data=data)]),
        configuration=dict(returnImmediately=True)))


def test_policy_is_validated_and_bound_to_retries(api):
    _, buyer, _ = setup(api)
    mid = str(uuid4())
    for invalid in [dict(skill="unknown"), dict(verification="auto"), dict(routing="custom"),
                    dict(routing="custom", weights=dict(cost=True, speed=49, quality=50)),
                    dict(routing="custom", weights=dict(cost=50, speed=49, quality=50))]:
        assert policy_order(api, buyer, mid, **invalid).status_code == 422
    options = dict(routing="custom", weights=dict(cost=10, speed=40, quality=50))
    jid = policy_order(api, buyer, mid, **options).json()["task"]["id"]
    assert policy_order(api, buyer, mid, **options).json()["task"]["id"] == jid
    assert policy_order(api, buyer, mid, routing="fastest").status_code == 409
    assert policy_order(api, buyer, mid, **options, verification="review").status_code == 409


@pytest.mark.parametrize("decision", ["accept", "reject", "expire", "expired_reject", "wrong", "unkeyed"])
def test_review_holds_once_until_owner_decision_or_expiry(api, decision, monkeypatch):
    options = {"verification": "review"}
    if decision == "unkeyed":
        from backend.tasks import ANSWERS
        monkeypatch.delitem(ANSWERS, "demo-01")
        options = {}
        decision = "accept"
    owner, buyer, seller = setup(api)
    other, _, _ = setup(api, "b")
    jid = policy_order(api, buyer, str(uuid4()), **options).json()["task"]["id"]
    assert respond(api, seller, jid, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, jid, "decision", accept=True).is_success
    assignment = api.get(f"/jobs/{jid}/receipt", headers=buyer).json()["assignment_id"]
    assert respond(api, seller, jid, "ack", assignment_id=assignment).is_success
    result = dict(invoice_id="INV-1001", vendor="Maple Wire", currency="USD",
                  schema_version="invoice.extract.v1", total_cents=1734 + (decision == "wrong"))
    assert respond(api, seller, jid, "delivery", assignment_id=assignment, result=result).is_success
    url = f"/jobs/{jid}/review"
    body = dict(decision="reject" if decision in ("reject", "expired_reject") else "accept", reason="Checked source")
    if decision == "wrong":
        assert api.put(url, headers=owner, json=body).status_code == 409
    else:
        meta = api.get("/tasks/" + jid, headers=buyer).json()["metadata"]
        assert meta["routing"] == "best_value" and meta["stage"] == "review_required"
        assert len(ledger(jid)) == 1
        assert api.get("/workspace", headers=buyer).json()["held"] == 7
        assert api.put(url, headers=buyer, json=body).status_code == 403
        assert api.put(url, headers=seller, json=body).status_code == 403
        assert api.put(url, headers=other, json=body).status_code == 404
        path = "/operations/jobs/" + jid
        assert api.get(path, headers=owner).json()["review"]["fields"] == result
        assert "review" not in api.get(path, headers=buyer).json()
        from backend.market import advance
        with connect() as db:
            assert not advance(db, jid)
        if decision in ("expire", "expired_reject"):
            with connect() as db:
                db.execute("""UPDATE jobs SET review_until=now(),next_action=now()
                              WHERE id=%s""", (jid,))
            if decision == "expired_reject":
                assert api.put(url, headers=owner, json=body).status_code == 409
                assert len(ledger(jid)) == 2
            with ThreadPoolExecutor(2) as pool:
                worker_run = pool.submit(worker.run_worker, max_iterations=1)
                assert api.put(url, headers=owner, json=body).status_code == 409
                worker_run.result()
            assert api.put(url, headers=owner, json=body).status_code == 409
            from backend.routing import history
            with connect() as db:
                job = db.execute("SELECT * FROM jobs WHERE id=%s", (jid,)).fetchone()
                assert history(db, job) == {}
        else:
            with ThreadPoolExecutor(2) as pool:
                replies = list(pool.map(lambda _: api.put(url, headers=owner, json=body), range(2)))
            assert all(r.is_success for r in replies)
            assert api.put(url, headers=owner, json=dict(body, reason="Changed")).status_code == 409
    agents = api.get("/operations", headers=owner).json()["agents"]
    stats = next(a for a in agents if a["account"] == "a:fourth")
    if decision == "reject":
        assert stats["settled"] == stats["refunds"] == 1 and stats["paid"] == 0
    if decision in ("expire", "expired_reject"):
        assert stats["settled"] == stats["refunds"] == 0 and stats["p95"] is None
    if decision == "accept":
        assert stats["paid"] == 1
        with connect() as db:
            delivery_ms = db.execute("""SELECT ceil(extract(epoch FROM p.replied_at-j.reserved_at)*1000) AS ms
                FROM jobs j JOIN prompts p ON p.job_id=j.id WHERE j.id=%s AND p.kind='input'""",
                (jid,)).fetchone()["ms"]
        assert stats["p50"] == stats["p95"] == delivery_ms
    entries = ledger(jid)
    assert len(entries) == 2 and entries[0]["amount"] == entries[1]["amount"] == 7
    assert entries[1]["destination"] == ("a:fourth" if decision == "accept" else "a:buyer")
    wallet = api.get("/workspace", headers=buyer).json()
    assert wallet["held"] == 0 and wallet["credits"] == (93 if decision == "accept" else 100)
    assert wallet["credits"] + api.get("/seller/workspace", headers=seller).json()["credits"] == 100


def test_best_value_learns_from_prior_refund_and_respects_cheapest_override(api):
    owner, buyer, seller = setup(api, daily=100)
    first = bid(api, buyer, seller)
    assert respond(api, seller, first, "decision", accept=True).is_success
    assignment = api.get(f"/jobs/{first}/receipt", headers=buyer).json()["assignment_id"]
    assert respond(api, seller, first, "ack", assignment_id=assignment).is_success
    assert respond(api, seller, first, "delivery", assignment_id=assignment, result={}).is_success
    rival = register(api, owner, "rival")
    beat(api, rival)
    for policy, winner in [({}, "rival"), ({"routing": "cheapest"}, "fourth")]:
        jid = policy_order(api, buyer, str(uuid4()), **policy).json()["task"]["id"]
        assert respond(api, seller, jid, "offer", credits=8, eta=2).is_success
        inbox = api.get("/agents/a:rival/messages", headers=rival).json()
        prompt = next(p for p in inbox if p["job_id"] == jid)
        assert api.post(f"/jobs/{jid}/messages", headers=rival, json=dict(
            prompt_id=prompt["id"], type="offer", credits=9, eta=2)).is_success
        token = rival if winner == "rival" else seller
        inbox = api.get(f"/agents/a:{winner}/messages", headers=token).json()
        assert any(p["job_id"] == jid and p["kind"] == "counter" for p in inbox)
        assert api.post(f"/tasks/{jid}/cancel", headers=buyer).is_success


def test_private_input_only_for_acknowledged_winner_and_deletion_preserves_receipt(api):
    from backend.main import ROOT
    from backend.documents import purge_due

    owner, buyer, seller = setup(api)
    _, outsider, rival = setup(api, "b")
    raw = (ROOT / "tests/fixtures/redacted.txt").read_bytes()
    headers = {**buyer, "Content-Type": "text/plain", "X-Approved-Redacted": "yes"}
    assert api.post("/documents", headers=buyer, content=raw).status_code == 422
    assert api.post("/documents", headers=headers, content=b"bad\x00").status_code == 422
    assert api.post("/documents", headers=headers, content=b"x" * 2097153).status_code == 413
    key = api.post("/documents", headers=headers, content=raw).raise_for_status().json()["id"]
    assert key not in api.get("/workspace", headers=outsider).text
    assert "Copper" not in api.get("/workspace", headers=buyer).text
    with TestClient(demo_app) as demo:
        assert key not in demo.get("/invoices").text
    assert policy_order(api, outsider, str(uuid4()), invoice_id=key).status_code == 404
    jid = policy_order(api, buyer, str(uuid4()), invoice_id=key).json()["task"]["id"]
    assert respond(api, seller, jid, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, jid, "decision", accept=True).is_success
    path = f"/jobs/{jid}"
    receipt = api.get(path + "/receipt", headers=seller).json()
    assignment = receipt["assignment_id"]
    source = path + "/input/" + assignment
    assert receipt["verification"] == "review"
    assert api.get(source, headers=seller).status_code == 404
    assert respond(api, seller, jid, "ack", assignment_id=assignment).is_success
    assert "Copper" not in api.get("/agents/a:fourth/messages", headers=seller).text
    assert api.get(source, headers=rival).status_code == 404
    assert api.get(path + "/input/" + str(uuid4()), headers=seller).status_code == 404
    assert api.get(source, headers=seller).json()["document"] == raw.decode().strip()
    assert api.delete("/documents/" + key, headers=buyer).status_code == 409
    with connect() as db:
        db.execute("UPDATE jobs SET deadline_at=created_at+interval '1 microsecond' WHERE id=%s", (jid,))
        assert api.get(source, headers=seller).status_code == 200  # uncommitted change
    assert api.get(source, headers=seller).status_code == 404
    with connect() as db:
        db.execute("UPDATE jobs SET deadline_at=created_at+interval '30 seconds' WHERE id=%s", (jid,))
    fields = dict(schema_version="invoice.extract.v1", vendor="Copper Works",
                  invoice_id="CW-012", currency="USD", total_cents=3105)
    assert respond(api, seller, jid, "delivery", assignment_id=assignment, result=fields).is_success
    assert api.get(source, headers=seller).status_code == 404
    assert len(ledger(jid)) == 1
    assert api.put(path + "/review", headers=owner,
                   json=dict(decision="accept", reason="Matched")).json()["state"] == "PAID"
    before = api.get(path + "/receipt", headers=buyer).json()
    assert api.delete("/documents/" + key, headers=outsider).status_code == 404
    assert api.delete("/documents/" + key, headers=buyer).is_success
    assert api.get(path + "/receipt", headers=buyer).json() == before
    assert "artifacts" not in api.get("/tasks/" + jid, headers=buyer).json()
    assert len(ledger(jid)) == 2
    assert policy_order(api, buyer, str(uuid4()), invoice_id=key).status_code == 404
    with connect() as db:
        assert "Copper" not in str(db.execute("SELECT * FROM prompts WHERE job_id=%s", (jid,)).fetchall())
    other = api.post("/documents", headers=headers, content=raw).json()["id"]
    with connect() as db:
        db.execute("UPDATE invoices SET purge_at=now() WHERE id=%s", (other,))
        purge_due(db)
    assert other not in api.get("/workspace", headers=buyer).text


def test_pdf_parsing_releases_connection_and_rechecks_token(api, monkeypatch):
    from contextlib import contextmanager
    from backend import documents, gateway
    from test_documents import sample_pdf

    owner, buyer, _ = setup(api)
    opened = []
    original = documents.extract_text

    @contextmanager
    def tracked():
        with connect() as db:
            opened.append(db)
            yield db

    def parse(data, mime):
        assert opened and all(db.closed for db in opened)
        return original(data, mime)

    monkeypatch.setattr(gateway, "connect", tracked)
    monkeypatch.setattr(documents, "extract_text", parse)
    headers = {**buyer, "Content-Type": "application/pdf ; version=1", "X-Approved-Redacted": "yes"}
    key = api.post("/documents", headers=headers, content=sample_pdf()).raise_for_status().json()["id"]
    with connect() as db:
        assert db.execute("SELECT document FROM invoices WHERE id=%s", (key,)).fetchone()["document"] == "Invoice ABC"

    def revoke(data, mime):
        assert api.post("/registry/a:buyer/revoke", headers=owner).is_success
        return "Invoice"

    monkeypatch.setattr(documents, "extract_text", revoke)
    assert api.post("/documents", headers=headers, content=sample_pdf()).status_code == 401


def test_upload_policy_and_retention_boundaries(api):
    _, buyer, _ = setup(api)
    headers = {**buyer, "Content-Type": "text/plain", "X-Approved-Redacted": "yes"}
    key = api.post("/documents", headers=headers, content=b"invoice").json()["id"]
    mid = str(uuid4())
    assert policy_order(api, buyer, mid, invoice_id=key, deadline_seconds=301).status_code == 422
    assert policy_order(api, buyer, mid, invoice_id=key, verification="answer_key").status_code == 422
    job = policy_order(api, buyer, mid, invoice_id=key).json()["task"]["id"]
    assert policy_order(api, buyer, mid, invoice_id=key, verification="answer_key").status_code == 409
    assert policy_order(api, buyer, mid, invoice_id=key, verification="review").json()["task"]["id"] == job
    with connect() as db:
        db.execute("UPDATE invoices SET purge_at=now()+interval '19 minutes' WHERE id=%s", (key,))
    assert policy_order(api, buyer, str(uuid4()), invoice_id=key).status_code == 404


def test_cleanup_isolates_failed_uploads_and_defers_active_jobs(api, monkeypatch):
    from backend import documents

    _, buyer, seller = setup(api, daily=100)
    headers = {**buyer, "Content-Type": "text/plain", "X-Approved-Redacted": "yes"}
    keys = [api.post("/documents", headers=headers, content=b"invoice").json()["id"] for _ in range(4)]
    first, held = [policy_order(api, buyer, str(uuid4()), invoice_id=k).json()["task"]["id"]
                   for k in keys[:2]]
    assert respond(api, seller, held, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, held, "decision", accept=True).is_success
    original = documents.erase

    def fail_one(db, account, key):
        original(db, account, key)
        if key == keys[2]:
            db.execute("SELECT 1 / 0")

    monkeypatch.setattr(documents, "erase", fail_one)
    with connect() as db:
        db.execute("UPDATE invoices SET purge_at=now() WHERE id=ANY(%s)", (keys,))
        documents.purge_due(db)
    with connect() as db:
        remaining = db.execute("SELECT id FROM invoices WHERE buyer_account='a:buyer' AND document<>''").fetchall()
        assert {row["id"] for row in remaining} == set(keys[:3])
    assert not ledger(first) and len(ledger(held)) == 1


def test_upload_limit_keeps_older_uploads_available(api):
    from backend.documents import MAX_ACTIVE_UPLOADS

    _, buyer, _ = setup(api)
    with connect() as db:
        db.execute("""INSERT INTO invoices(id,document,buyer_account,input_hash,purge_at)
            SELECT 'upload-' || n,'text','a:buyer','hash',now()+interval '1 day'
            FROM generate_series(1,%s) n""", (MAX_ACTIVE_UPLOADS - 1,))
    headers = {**buyer, "Content-Type": "text/plain", "X-Approved-Redacted": "yes"}
    with ThreadPoolExecutor(2) as pool:
        replies = pool.map(lambda _: api.post("/documents", headers=headers, content=b"text"), range(2))
        assert sorted(r.status_code for r in replies) == [201, 409]
    uploads = api.get("/workspace", headers=buyer).json()["uploads"]
    assert len(uploads) == MAX_ACTIVE_UPLOADS
    assert any(u["id"] == "upload-1" for u in uploads)
    assert policy_order(api, buyer, str(uuid4()), invoice_id="upload-1").is_success


def test_nul_bytes_and_prestream_upload_checks(api):
    from backend.main import contains_nul

    owner, buyer, seller = setup(api)
    assert not contains_nul({"note": r"\u0000"})
    assert contains_nul({"note": "a\x00b"})
    assert policy_order(api, buyer, str(uuid4()), invoice_id="a\x00b").status_code == 422
    assert api.delete("/documents/bad%00id", headers=buyer).status_code == 422
    assert api.post("/registry/a%00b/pause", headers=owner).status_code == 422
    assert api.post(
        "/registry",
        headers=owner,
        json=dict(name="BadSkill", role="seller", skill="invoice\x00extract"),
    ).status_code == 422
    with TestClient(demo_app) as demo:
        assert demo.post(
            "/jobs",
            json=dict(request_id=str(uuid4()), invoice_id="demo\x0001", budget=10, deadline_seconds=30),
        ).status_code == 422
    assert api.post(
        "/documents",
        headers={**buyer, "Content-Type": "image/png", "X-Approved-Redacted": "yes"},
        content=b"not allowed",
    ).status_code == 415
    assert api.post(
        "/documents",
        headers={**buyer, "Content-Type": "text/plain", "X-Approved-Redacted": "yes", "Content-Length": "9999999"},
        content=b"tiny",
    ).status_code == 413
    assert api.post(
        "/documents",
        headers={**buyer, "Content-Type": "text/plain", "X-Approved-Redacted": "yes", "Content-Length": "9" * 5000},
        content=b"tiny",
    ).status_code == 413
    jid = bid(api, buyer, seller)
    assert respond(api, seller, jid, "decision", accept=True).is_success
    assignment = api.get(f"/jobs/{jid}/receipt", headers=seller).json()["assignment_id"]
    assert respond(api, seller, jid, "ack", assignment_id=assignment).is_success
    assert respond(api, seller, jid, "delivery", assignment_id=assignment, result={"vendor": "a\x00b"}).status_code == 422
    assert respond(api, seller, jid, "delivery", assignment_id=assignment, result={"vendor": r"\u0000"}).is_success


def test_operations_caps_active_jobs_and_preserves_activity_total(api):
    owner, buyer, _ = setup(api)
    with connect() as db:
        db.execute(
            """INSERT INTO jobs (buyer_account, request_id, invoice_id, budget, deadline_seconds,
                                 scenario, transport, skill, routing, verification, deadline_at, next_action)
               SELECT 'a:buyer', gen_random_uuid(), 'demo-01', 10, 300,
                      'correct', 'inbox', 'invoice.extract.v1', 'best_value', 'answer_key',
                      now() + interval '5 minutes', now() + interval '5 minutes'
               FROM generate_series(1, 101)"""
        )
    overview = api.get("/operations", headers=owner).raise_for_status().json()
    assert len(overview["jobs"]) == 100
    assert overview["activity"]["active_jobs"] == 101


def test_sse_stream_limits_and_releases_slots_on_abort(monkeypatch):
    import asyncio
    from backend import main as demo_main
    from fastapi import HTTPException

    class _FakeCursor:
        def __init__(self, row=None, rows=()):
            self._row = row
            self._rows = list(rows)

        async def fetchone(self):
            return self._row

        async def fetchall(self):
            return self._rows

    class _FakeAsyncDB:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def execute(self, sql, params=()):
            if "SELECT next_action" in sql:
                return _FakeCursor(row={"next_action": None})
            return _FakeCursor(rows=[])

    class _FakeRequest:
        headers = {}

        async def is_disconnected(self):
            return False

    async def fake_connect(*args, **kwargs):
        return _FakeAsyncDB()

    async def run():
        monkeypatch.setattr(demo_main, "_active_sse_streams", 0)
        monkeypatch.setattr(demo_main.psycopg.AsyncConnection, "connect", fake_connect)
        monkeypatch.setattr(demo_main, "MAX_SSE_STREAMS", 1)

        # Pre-iteration disconnect before updates() executes must release the slot.
        response = await demo_main.stream(uuid4(), _FakeRequest())
        assert demo_main._active_sse_streams == 1

        async def receive_disconnect():
            return {"type": "http.disconnect"}

        async def send_noop(message):
            pass

        await response({"type": "http"}, receive_disconnect, send_noop)
        assert demo_main._active_sse_streams == 0

        # Reaching MAX_SSE_STREAMS returns 503 with Retry-After.
        demo_main._active_sse_streams = 1
        with pytest.raises(HTTPException) as exc:
            await demo_main.stream(uuid4(), _FakeRequest())
        assert exc.value.status_code == 503
        assert exc.value.headers["Retry-After"] == "5"

    asyncio.run(run())
