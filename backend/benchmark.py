"""Exercise real transactions on a disposable database with controlled job time."""
import json
import random
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

from backend.main import JobRequest, Response, connect, initialize, submit
from backend.market import advance


def create(scenario="correct", budget=10, deadline=30, number=1):
    return submit(JobRequest(request_id=uuid4(), invoice_id=f"demo-{number:02}",
                             budget=budget, deadline_seconds=deadline,
                             scenario=scenario), Response())


def step(job, seconds):
    with connect() as db:
        return advance(db, job["id"], job["created_at"] + timedelta(seconds=seconds))


def process(case):
    scenario, budget, deadline, invoice = case
    start = time.perf_counter()
    job = create(*case)
    step(job, 0)
    step(job, 1)
    elapsed = (time.perf_counter() - start) * 1000
    if budget != 7:
        step(job, deadline if scenario == "expired" else deadline - 1)
    return str(job["id"]), (round(elapsed, 3) if budget != 7 else None)


def run():
    if os.getenv("DISPOSABLE_DB") != "yes":
        raise RuntimeError("Use make benchmark with an isolated database")
    initialize()
    with connect() as db:
        assert not db.execute("SELECT 1 FROM jobs").fetchone()
        db.execute("UPDATE accounts SET credits=1000 WHERE id='buyer'")
    cases = [("correct", 10, 30)] * 50 + [("wrong_total", 10, 30)] * 20
    cases += [("expired", 10, 30), ("correct", 7, 30), ("correct", 10, 60)] * 10
    manifest = [(*case, i % 10 + 1) for i, case in enumerate(cases)]
    random.Random(42).shuffle(manifest)
    with ThreadPoolExecutor(10) as pool:
        times = dict(pool.map(process, manifest))
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        data = {
            "jobs": db.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC, id DESC"
            ).fetchall(),
            "accounts": db.execute("SELECT * FROM accounts ORDER BY id").fetchall(),
            "ledger": db.execute("SELECT * FROM transfers ORDER BY id DESC").fetchall(),
        }
    accounts = {a["id"]: a["credits"] for a in data["accounts"]}
    replay = dict(buyer=1000, S01=0, S02=0, S03=0)
    for row in reversed(data["ledger"]):
        src, dst, amount = row["source"], row["destination"], row["amount"]
        replay[src] -= amount
        replay[dst] = replay.get(dst, 0) + amount
        assert min(replay.values()) >= 0 and sum(replay.values()) == 1000
    assert accounts == {k: v for k, v in replay.items() if k in accounts}
    assert accounts == dict(buyer=600, S01=50, S02=350, S03=0)
    assert len(data["jobs"]) == 100 and len(data["ledger"]) == 180
    for job in data["jobs"]:
        rows = [r for r in data["ledger"] if r["job_id"] == job["id"]]
        assert job["reserved"] == 0
        if job["budget"] == 7:
            assert job["state"] == "UNMATCHED" and not rows
            continue
        paid = job["scenario"] == "correct"
        assert job["state"] == ("PAID" if paid else "REFUNDED")
        seller, price = ("S01", 5) if job["deadline_seconds"] == 60 else ("S02", 7)
        reserve = f"reserve/{job['id']}"
        assert [(r["source"], r["destination"], r["amount"]) for r in rows] == [
            (reserve, seller if paid else "buyer", price), ("buyer", reserve, price)]
    samples = [t for t in times.values() if t is not None]
    print(json.dumps(dict(seed=42, workers=10, clock="controlled", accounts=accounts,
                          match_rate=len(samples)/100, median_ms=statistics.median(samples),
                          outcomes={s: sum(j["state"] == s for j in data["jobs"])
                                    for s in ["PAID", "REFUNDED", "UNMATCHED"]},
                          agreement_ms=times, transfers=data["ledger"]), default=str))


if __name__ == "__main__":
    run()
