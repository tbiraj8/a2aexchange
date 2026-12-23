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
            db.execute("TRUNCATE jobs CASCADE")
        yield session
        with connect() as db:
            db.execute("TRUNCATE jobs CASCADE")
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
    owner, buyer, seller = setup(api, daily=7, per_job=10)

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
    assert api.put("/grant", headers=owner, json=dict(per_job=10, daily=7, sellers=None)).is_success

    # Valid job uses the full 7-credit daily allowance on reservation.
    mid = str(uuid4())
    first = submit_job(budget=10, mid=mid)
    assert first.status_code == 200, first.text
    jid = first.json()["task"]["id"]
    assert respond(api, seller, jid, "offer", credits=8, eta=2).is_success
    assert respond(api, seller, jid, "decision", accept=True).is_success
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
    assert submit_job(budget=10).status_code == 403
    assert [
        (p["id"], p["job_id"], p["kind"])
        for p in api.get("/agents/a:fourth/messages", headers=seller).json()
    ] == pending


def test_workspace_reuses_single_db_connection_per_request(api, monkeypatch):
    from backend import gateway

    _, buyer, seller = setup(api)
    calls = 0
    real_connect = gateway.connect

    def counting_connect():
        nonlocal calls
        calls += 1
        return real_connect()

    monkeypatch.setattr(gateway, "connect", counting_connect)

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
    assert receipt == api.get(path, headers=seller).json()
    assert receipt["unit"] == "simulated_credits"
    assert receipt["price"] == 7 and receipt["verifier_version"] == "usd.v1"
    digest = receipt.pop("sha256")
    canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert digest == hashlib.sha256(canonical.encode()).hexdigest()
    assert "document" not in receipt and "Maple Wire" not in canonical
