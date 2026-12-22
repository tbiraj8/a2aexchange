import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.main import ROOT, app


@pytest.fixture
def client():
    with TestClient(app) as session:
        yield session


def payload():
    return dict(request_id=str(uuid4()), invoice_id="demo-01", budget=10, deadline_seconds=30)


def test_concurrent_retry_persists_one_open_job(client):
    data = payload()
    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(lambda _: client.post("/jobs", json=data), range(10)))
    assert sorted(r.status_code for r in results) == [200] * 9 + [201]
    job = results[0].json()
    assert all(r.json() == job for r in results)
    assert job["state"] == "OPEN"
    duration = datetime.fromisoformat(job["deadline_at"]) - datetime.fromisoformat(job["created_at"])
    assert duration.total_seconds() == 30
    assert client.get("/jobs/" + job["id"]).json() == job
    assert client.get("/jobs").json().count(job) == 1
    assert client.post("/jobs", json={**data, "budget": 9}).status_code == 409


@pytest.mark.parametrize("field", ["budget", "deadline_seconds"])
@pytest.mark.parametrize("value", [0, -1, 1.5, True, "10", 2**31])
def test_reject_invalid_limits(client, field, value):
    assert client.post("/jobs", json={**payload(), field: value}).status_code == 422


def test_missing_resources(client):
    assert client.get(f"/jobs/{uuid4()}").status_code == 404
    assert client.post("/jobs", json={**payload(), "invoice_id": "missing"}).status_code == 404


def test_seed_data(client):
    fixtures = ROOT / "tests/fixtures"
    answers = json.loads((fixtures / "answers.json").read_text())
    responses = json.loads((fixtures / "responses.json").read_text())
    docs = client.get("/invoices").json()
    assert len(docs) == len(answers) == 10
    assert responses == answers
    for doc in docs:
        assert set(doc) == {"id", "document"}
        answer = answers[doc["id"]]
        cents = answer["total_cents"]
        for field in [answer["vendor"], answer["invoice_id"], f"{cents//100}.{cents%100:02}"]:
            assert field in doc["document"]
    balances = client.get("/balances").json()
    assert {a["id"]: a["credits"] for a in balances} == dict(buyer=100, S01=0, S02=0, S03=0)
