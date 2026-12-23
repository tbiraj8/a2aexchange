import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.gateway import app
from backend.main import connect, ledger
from backend.market import advance


def headers(agent):
    return {"Authorization": f"Bearer demo-{agent}", "A2A-Version": "1.0"}


@pytest.fixture
def api(monkeypatch):
    if os.getenv("DISPOSABLE_DB") != "yes":
        pytest.skip("Use make test")
    for name in ["buyer", "S01", "S02", "S03"]:
        monkeypatch.setenv("TOKEN_" + name.upper(), "demo-" + name)
    with TestClient(app) as client:
        with connect() as db:
            db.execute("TRUNCATE jobs CASCADE")
            db.execute("UPDATE accounts SET credits=CASE WHEN id='buyer' THEN 100 ELSE 0 END")
        yield client


def send(api, budget=10, mid=None):
    data = dict(invoice_id="demo-01", budget=budget, deadline_seconds=30)
    message = dict(role="ROLE_USER", messageId=mid or str(uuid4()), parts=[dict(data=data)])
    return api.post("/message:send", headers={**headers("buyer"),
                    "Content-Type": "application/a2a+json"},
                    json=dict(message=message, configuration=dict(returnImmediately=True)))


def inbox(api, actor):
    return api.get(f"/agents/{actor}/messages", headers=headers(actor)).json()


def reply(api, actor, prompt, **body):
    return api.post(f"/jobs/{prompt['job_id']}/messages", headers=headers(actor),
                    json=dict(prompt_id=prompt["id"], **body))


def trade(api, cap=10):
    task = send(api, cap).json()["task"]
    for agent, credits, eta in [("S03", 11, 8), ("S02", 8, 20), ("S01", 6, 45)]:
        prompt, = inbox(api, agent)
        assert "document" not in prompt["payload"]
        assert reply(api, agent, prompt, type="offer", credits=credits, eta=eta).is_success
    return task["id"]


def accept(api):
    jid = trade(api)
    prompt, = inbox(api, "S02")
    assert prompt["payload"] == {"credits": 7}
    assert reply(api, "S02", prompt, type="decision", accept=True).is_success
    award, = inbox(api, "S02")
    assert "document" not in award["payload"]
    return jid, award


def test_discovery_and_retry(api):
    card = api.get("/.well-known/agent-card.json").json()
    assert card["supportedInterfaces"][0]["protocolBinding"] == "HTTP+JSON"
    mid = str(uuid4())
    task = send(api, mid=mid).json()["task"]
    assert send(api, mid=mid).json()["task"] == task
    assert send(api, 9, mid).status_code == 409
    assert api.get("/tasks/" + task["id"]).status_code == 401
    assert api.get("/tasks/" + task["id"], headers=headers("S01")).status_code == 403
    assert api.get("/agents/S02/messages", headers=headers("S01")).status_code == 403
    prompt, = inbox(api, "S01")
    assert reply(api, "S02", prompt, type="offer", credits=5, eta=1).status_code == 404
    assert reply(api, "S01", prompt, type="decision", accept=True).status_code == 409
    assert inbox(api, "S01") == [prompt]


@pytest.mark.parametrize("total,state", [(1734, "PAID"), (1735, "REFUNDED"),
                                         (True, "REFUNDED")])
def test_assignment_and_concurrent_replay(api, total, state):
    jid, award = accept(api)
    key = award["payload"]["assignment_id"]
    assert api.get(f"/jobs/{jid}/receipt", headers=headers("S01")).status_code == 404
    assert reply(api, "S02", award, type="ack", assignment_id=str(uuid4())).status_code == 409
    assert reply(api, "S02", award, type="ack", assignment_id=key).is_success
    work, = inbox(api, "S02")
    assert "Maple Wire" in work["payload"]["document"]
    result = dict(vendor="Maple Wire", invoice_id="INV-1001", total_cents=total)

    def deliver(value):
        return reply(api, "S02", work, type="delivery", assignment_id=key, result=value)

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(deliver, [result, result])
    assert first.is_success and first.json() == second.json()
    assert deliver(dict(result, total_cents=0)).status_code == 409
    assert not inbox(api, "S02") and len(ledger(jid)) == 2
    task = api.get("/tasks/" + jid, headers=headers("buyer")).json()
    assert task["metadata"]["outcome"] == state
    assert ("artifacts" in task) == (state == "PAID")
    assert api.get(f"/jobs/{jid}/receipt", headers=headers("S02")).json()["state"] == state


def test_decline_moves_to_next_offer(api):
    jid = trade(api, 11)
    counter, = inbox(api, "S02")
    assert reply(api, "S02", counter, type="decision", accept=False).is_success
    fallback, = inbox(api, "S03")
    assert fallback["payload"] == {"credits": 10}
    assert not ledger(jid)


def test_timeout_cannot_substitute_recorded_success(api):
    jid, award = accept(api)
    with connect() as db:
        db.execute("""UPDATE jobs SET created_at=now()-interval '31 seconds',
                      deadline_at=now()-interval '1 second',next_action=now() WHERE id=%s""", (jid,))
    with connect() as db:
        assert advance(db)
    assert ledger(jid)[1]["destination"] == "buyer"
    assert not inbox(api, "S02")
    assert reply(api, "S02", award, type="ack",
                 assignment_id=award["payload"]["assignment_id"]).status_code == 409


def test_offline_competitors_do_not_block_selection(api):
    jid = send(api).json()["task"]["id"]
    prompt, = inbox(api, "S02")
    assert reply(api, "S02", prompt, type="offer", credits=8, eta=20).is_success
    with connect() as db:
        db.execute("UPDATE jobs SET next_action=now() WHERE id=%s", (jid,))
        db.execute("UPDATE prompts SET expires_at=now() WHERE job_id=%s", (jid,))
    with connect() as db:
        assert advance(db)
    assert not inbox(api, "S01")
    counter, = inbox(api, "S02")
    assert counter["payload"] == {"credits": 7}


def test_expired_counter_moves_on(api):
    jid = trade(api, 11)
    first, = inbox(api, "S02")
    with connect() as db:
        db.execute("UPDATE jobs SET next_action=now() WHERE id=%s", (jid,))
        db.execute("UPDATE prompts SET expires_at=now() WHERE id=%s", (first["id"],))
    with connect() as db:
        assert advance(db)
    assert reply(api, "S02", first, type="decision", accept=True).status_code == 409
    assert inbox(api, "S03")[0]["kind"] == "counter"
    assert not ledger(jid)


def test_missing_or_unsupported_a2a_version_returns_400(api):
    data = dict(invoice_id="demo-01", budget=10, deadline_seconds=30)
    message = dict(role="ROLE_USER", messageId=str(uuid4()), parts=[dict(data=data)])
    auth = {"Authorization": "Bearer demo-buyer"}
    for extra in [{}, {"A2A-Version": "2.0"}]:
        resp = api.post(
            "/message:send",
            headers={**auth, **extra, "Content-Type": "application/a2a+json"},
            json=dict(message=message, configuration=dict(returnImmediately=True)),
        )
        assert resp.status_code == 400
    jid = send(api).json()["task"]["id"]
    for extra in [{}, {"A2A-Version": "2.0"}]:
        assert api.get(f"/tasks/{jid}", headers={**auth, **extra}).status_code == 400


@pytest.mark.parametrize(
    "bad_result",
    [
        {"blob": "x" * 5000},
        {f"k{i}": i for i in range(17)},
        {"a": {"b": {"c": {"d": 1}}}},
        {"line_items": [{"amount_cents": 1}] * 51},
    ],
)
def test_oversized_or_deep_delivery_result_rejected(api, bad_result):
    jid, award = accept(api)
    key = award["payload"]["assignment_id"]
    assert reply(api, "S02", award, type="ack", assignment_id=key).is_success
    work, = inbox(api, "S02")
    assert reply(api, "S02", work, type="delivery", assignment_id=key, result=bad_result).status_code == 422


def test_delivery_schema_accepts_invariant_line_items_and_marketplace_metadata(api):
    from backend.gateway import Delivery
    from backend.policies import verify_invariant

    payload = {
        "vendor": "Maple Wire",
        "invoice_id": "INV-1001",
        "currency": "USD",
        "issue_date": "2026-12-22",
        "line_items": [{"amount_cents": 1000}, {"amount_cents": 500}],
        "tax_cents": 234,
        "total_cents": 1734,
    }
    delivery = Delivery(
        type="delivery",
        prompt_id=1,
        assignment_id=uuid4(),
        result=payload,
    )
    assert all(c["ok"] for c in verify_invariant(delivery.result))
    meta = api.get("/.well-known/marketplace.json").raise_for_status().json()
    assert meta["unit"] == "simulated_credits"
    assert meta["verifier_modes"] == ["answer_key"]
    assert meta["verifier_versions"] == ["legacy.v1", "usd.v1"]
    assert "canonicalization_version" not in meta
    assert meta["settlement"]["outcomes"] == [
        "PAID",
        "REFUNDED",
        "UNMATCHED",
        "UNFUNDED",
        "CANCELED",
    ]
    assert meta["roadmap"]["verifier_modes"] == ["invariant"]
    assert meta["roadmap"]["canonicalization_version"] == "canon.v1"
    assert meta["roadmap"]["unseen_invoice_outcome"] == "REVIEW_REQUIRED"
    assert meta["onboarding"]["public_registration"] is False
    # Verify advertised intake rejects unknown invoices rather than routing to review.
    unknown = api.post(
        "/message:send",
        headers={"Authorization": "Bearer demo-buyer", "A2A-Version": "1.0", "Content-Type": "application/a2a+json"},
        json=dict(
            message=dict(
                role="ROLE_USER",
                messageId=str(uuid4()),
                parts=[dict(data=dict(invoice_id="unseen-invoice", budget=10, deadline_seconds=30))],
            ),
            configuration=dict(returnImmediately=True),
        ),
    )
    assert unknown.status_code == 404
