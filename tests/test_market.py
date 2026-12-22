import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from backend.benchmark import create, step
from backend.main import connect, get_job, initialize, ledger
from backend.market import negotiate, verify


@pytest.fixture(autouse=True)
def fresh():
    if os.getenv("DISPOSABLE_DB") != "yes":
        pytest.skip("Use make test with an isolated database")
    initialize()
    with connect() as db:
        db.execute("TRUNCATE jobs CASCADE")
        db.execute("UPDATE accounts SET credits=CASE WHEN id='buyer' THEN 100 ELSE 0 END")


def test_selection():
    def bids():
        return [dict(id=s, expired=False, eta=8, quote=8) for s in ["S02", "S01"]]
    assert negotiate(bids(), 8, 8)["id"] == "S01"
    offers = bids()
    assert negotiate(offers, 8, 8, {"S01": 8, "S02": 7})["id"] == "S02"
    assert offers[1]["reason"].startswith("Declined")
    assert not negotiate(bids(), 8, 8, {"S01": 9, "S02": 9})
    assert not negotiate(bids(), 7, 8)
    assert not negotiate(bids(), 8, 7)
    assert not negotiate([dict(b, expired=True) for b in bids()], 8, 8)


@pytest.mark.parametrize("scenario,seconds,state", [
    ("correct", 21, "PAID"), ("wrong_total", 21, "REFUNDED"),
    ("correct", 30, "REFUNDED"), ("expired", 31, "REFUNDED")])
def test_settlement(scenario, seconds, state):
    job = create(scenario)
    step(job, 0)
    step(job, 1)
    assert get_job(job["id"])["reserved"] == 7
    assert not step(job, 20)
    step(job, seconds)
    assert get_job(job["id"])["state"] == state
    assert ledger(job["id"])[1]["destination"] == ("buyer" if state == "REFUNDED" else "S02")


def test_bad_delivery():
    expected = dict(vendor="A", invoice_id="X", total_cents=1)
    for invalid in [None, {}, dict(expected, vendor="B"), dict(expected, invoice_id=2),
                    dict(expected, total_cents=True), dict(expected, total_cents=1.0)]:
        assert not all(c["ok"] for c in verify(expected, invalid))


@pytest.mark.parametrize("last", [21, 30])
def test_races(last):
    with connect() as db:
        db.execute("UPDATE accounts SET credits=7 WHERE id='buyer'")
    jobs = [create(), create()]
    for job in jobs:
        step(job, 0)
    barrier = Barrier(2)

    def attempt(args):
        barrier.wait(timeout=10)
        try:
            return step(*args)
        except ValueError as err:
            assert "already closed" in str(err)
            return False

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(attempt, [(job, 1) for job in jobs]))
        results = [get_job(j["id"]) for j in jobs]
        assert sorted(j["state"] for j in results) == ["RESERVED", "UNFUNDED"]
        job = next(j for j in results if j["state"] == "RESERVED")
        assert sum(pool.map(attempt, [(job, 21), (job, last)])) == 1
    assert len(ledger(job["id"])) == 2
    with connect() as db:
        assert db.execute("SELECT sum(credits) total FROM accounts").fetchone()["total"] == 7


def test_worker_recovers_overdue_reservation_and_stream_resumes():
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.market import advance

    job = create("expired")
    step(job, 0)
    step(job, 1)
    with connect() as db:
        db.execute("""UPDATE jobs SET created_at=now()-interval '31 seconds',
                      deadline_at=now()-interval '1 second',next_action=now()
                      WHERE id=%s""", (job["id"],))
        last = db.execute("SELECT max(id) AS n FROM events").fetchone()["n"]
    # A fresh worker has no in-memory knowledge of the reservation.
    with connect() as db:
        assert advance(db)
    with TestClient(app) as client:
        response = client.get(f"/jobs/{job['id']}/events", headers={"Last-Event-ID": str(last)})
        assert response.text.count("id: ") == 1
        assert "Delivery expired" in response.text and "event: closed" in response.text
        assert client.get("/ledger", params={"job_id": str(job["id"])}).json()[1]["amount"] == 7
    assert get_job(job["id"])["state"] == "REFUNDED"


@pytest.mark.parametrize("budget,deadline,expected", [
    (7, 30, None), (8, 30, "S02"), (11, 30, "S02"), (10, 60, "S01"), (11, 15, "S03")])
def test_budget_experiments(budget, deadline, expected):
    job = create(budget=budget, deadline=deadline)
    step(job, 0)
    step(job, 1)
    assert get_job(job["id"])["seller"] == expected


def test_expiry_at_quote_cutoff():
    job = create()
    step(job, 0)
    step(job, 10)
    result = get_job(job["id"])
    assert result["state"] == "UNMATCHED"
    assert all("Offer expired" in b["reason"] for b in result["bids"])
    assert not ledger(job["id"])


def test_last_event_id_validation_and_empty_default():
    from fastapi.testclient import TestClient
    from backend.main import app

    job = create("correct")
    step(job, 0)
    step(job, 1)
    step(job, 21)
    with TestClient(app) as client:
        for bad in ["abc", "-1", "1.5"]:
            assert client.get(
                f"/jobs/{job['id']}/events", headers={"Last-Event-ID": bad}
            ).status_code == 400
        res = client.get(f"/jobs/{job['id']}/events", headers={"Last-Event-ID": ""})
        assert res.status_code == 200
        assert "id: " in res.text and "event: closed" in res.text


def test_paginated_reads_honor_limits_and_cursors():
    from fastapi.testclient import TestClient
    from backend.main import app

    jobs = [create("correct") for _ in range(3)]
    for job in jobs:
        step(job, 0)
        step(job, 1)
        step(job, 21)
    with TestClient(app) as client:
        first_page = client.get("/jobs", params={"limit": 2}).json()
        assert len(first_page) == 2
        second_page = client.get(
            "/jobs", params={"limit": 2, "before_id": first_page[-1]["id"]}
        ).json()
        assert len(second_page) == 1
        assert second_page[0]["id"] not in {j["id"] for j in first_page}

        ledger_page_1 = client.get("/ledger", params={"limit": 2}).json()
        assert len(ledger_page_1) == 2
        ledger_page_2 = client.get(
            "/ledger", params={"limit": 2, "before_id": ledger_page_1[-1]["id"]}
        ).json()
        assert len(ledger_page_2) == 2
        assert not ({r["id"] for r in ledger_page_1} & {r["id"] for r in ledger_page_2})

        snap = client.get("/snapshot", params={"limit": 2, "event_limit": 3}).json()
        assert len(snap["jobs"]) == 2
        assert len(snap["ledger"]) == 2
        assert len(snap["events"]) == 3

        assert client.get("/jobs", params={"limit": 0}).status_code == 422
        assert client.get("/ledger", params={"limit": 201}).status_code == 422


def test_ledger_cursor_direction_history_404_and_bigint_event_id():
    from fastapi.testclient import TestClient
    from uuid import uuid4
    from backend.main import MAX_BIGINT, app

    job = create("correct")
    step(job, 0)
    step(job, 1)
    step(job, 21)
    with TestClient(app) as client:
        rows = client.get("/ledger", params={"job_id": str(job["id"])}).json()
        assert len(rows) == 2
        first_id, second_id = rows[0]["id"], rows[1]["id"]
        assert first_id < second_id

        after = client.get(
            "/ledger", params={"job_id": str(job["id"]), "after_id": first_id}
        ).json()
        assert [r["id"] for r in after] == [second_id]

        before = client.get(
            "/ledger", params={"job_id": str(job["id"]), "before_id": second_id}
        ).json()
        assert [r["id"] for r in before] == [first_id]

        assert (
            client.get(
                "/ledger", params={"before_id": second_id, "after_id": first_id}
            ).status_code
            == 400
        )
        assert client.get("/jobs", params={"before_id": str(uuid4())}).status_code == 404
        assert (
            client.get(
                f"/jobs/{job['id']}/events",
                headers={"Last-Event-ID": str(MAX_BIGINT + 1)},
            ).status_code
            == 400
        )
        assert (
            client.get(
                f"/jobs/{job['id']}/events",
                headers={"Last-Event-ID": "9" * 5000},
            ).status_code
            == 400
        )
        assert client.get("/ledger", params={"before_id": MAX_BIGINT + 1}).status_code == 422
        assert client.get("/ledger", params={"after_id": MAX_BIGINT + 1}).status_code == 422


def test_snapshot_reserved_total_includes_holds_outside_first_page():
    from backend.main import snapshot

    held_job = create("correct")
    step(held_job, 0)
    step(held_job, 1)
    newer = create("correct")
    step(newer, 0)
    step(newer, 1)
    step(newer, 21)

    page = snapshot(limit=1)
    assert [j["id"] for j in page["jobs"]] == [newer["id"]]
    assert page["jobs"][0]["reserved"] == 0
    assert page["reserved_total"] == 7
