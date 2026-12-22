import json
from datetime import timedelta
from pathlib import Path

from psycopg.types.json import Jsonb

FIXTURES = Path(__file__).resolve().parents[1] / "tests/fixtures"
ANSWERS = json.loads((FIXTURES / "answers.json").read_text())
RESPONSES = json.loads((FIXTURES / "responses.json").read_text())
SELLERS = [("S01", "Budget", 6, 45), ("S02", "Standard", 8, 20),
           ("S03", "Priority", 11, 8)]
FLOORS = {"S01": 5, "S02": 7, "S03": 10}


def ranked(bids, budget, remaining):
    eligible = []
    for bid in bids:
        reasons = []
        if remaining < bid["eta"]:
            reasons.append(f'{bid["eta"]}s exceeds time left')
        if bid["quote"] > budget:
            reasons.append(f'Over budget by {bid["quote"] - budget}')
        if bid["expired"]:
            reasons.append("Offer expired")
        bid["reason"] = " · ".join(reasons) or "Eligible"
        if not reasons:
            eligible.append(bid)
    return sorted(eligible, key=lambda b: (b["quote"], b["id"]))


def negotiate(bids, budget, remaining, floors=FLOORS):
    for bid in ranked(bids, budget, remaining):
        bid["counter"] = bid["quote"] - 1
        floor = floors[bid["id"]]
        if bid["counter"] >= floor:
            bid["reason"] = f'Accepted {bid["counter"]} · floor {floor}'
            return bid
        bid["reason"] = f'Declined {bid["counter"]} · floor {floor}'
    return None


def verify(expected, actual):
    if not isinstance(actual, dict):
        actual = {}
    return [{"field": key, "expected": value, "actual": actual.get(key),
             "ok": type(actual.get(key)) is type(value) and actual.get(key) == value}
            for key, value in expected.items()]


def event(db, jid, message):
    db.execute("INSERT INTO events(job_id,message) VALUES (%s,%s)", (jid, message))


def transfer(db, job, phase, recipient=None):
    reserve = f"reserve/{job['id']}"
    source, dest = (reserve, recipient) if recipient else ("buyer", reserve)
    db.execute("""INSERT INTO transfers(job_id,phase,source,destination,amount)
                  VALUES (%s,%s,%s,%s,%s)""",
               (job["id"], phase, source, dest, job["price"]))


def clock(db, simulated):
    return simulated or db.execute("SELECT clock_timestamp() AS t").fetchone()["t"]


def advance(db, jid=None, simulated=None):
    # Claim one action per transaction. Tests may supply a controlled clock.
    if jid:
        job = db.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE", (jid,)).fetchone()
        if not job or not job["next_action"]:
            raise ValueError("Job missing or already closed")
    else:
        job = db.execute("""SELECT * FROM jobs WHERE next_action <= clock_timestamp()
                            ORDER BY next_action LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
        if not job:
            return False
    now = clock(db, simulated)
    if now < job["next_action"] and now < job["deadline_at"]:
        return False
    jid = job["id"]
    bids = job["bids"]
    if job["transport"] == "inbox":
        from backend.exchange import timeout
        timeout(db, job)
    elif job["state"] == "RESERVED":
        settle(db, job, simulated)
    elif now >= job["deadline_at"]:
        close(db, jid, "UNMATCHED", "Deadline passed before agreement", bids)
    elif not bids:
        for sid, name, quote, eta in SELLERS:
            bids.append(dict(id=sid, name=name, quote=quote, eta=eta,
                             expires=(now + timedelta(seconds=10)).timestamp(),
                             reason="Reviewing"))
            event(db, jid, f"{name} quoted {quote} credits · {eta}s")
        # Avoid consuming scarce time on short-deadline jobs.
        delay = 1 if (job["deadline_at"] - now).total_seconds() > 10 else 0
        db.execute("UPDATE jobs SET bids=%s,next_action=%s WHERE id=%s",
                   (Jsonb(bids), now + timedelta(seconds=delay), jid))
    else:
        db.execute("SELECT id FROM accounts WHERE id='buyer' FOR NO KEY UPDATE")
        now = clock(db, simulated)
        for bid in bids:
            bid["expired"] = bid["expires"] <= now.timestamp()
        winner = negotiate(bids, job["budget"], (job["deadline_at"] - now).total_seconds())
        for bid in bids:
            event(db, jid, f'{bid["name"]} · {bid["reason"]}')
        if not winner:
            close(db, jid, "UNMATCHED", "No acceptable offer", bids)
            return True
        reserve(db, job, winner, now)
    return True


def reserve(db, job, winner, now):
    jid, bids = job["id"], job["bids"]
    price = job["price"] = winner["counter"]
    if not db.execute("""UPDATE accounts SET credits=credits-%s
                         WHERE id='buyer' AND credits >= %s""", (price, price)).rowcount:
        close(db, jid, "UNFUNDED", "Insufficient buyer credits", bids)
        return False
    due = (job["deadline_at"] if job["scenario"] == "expired" or job["transport"] == "inbox"
           else now + timedelta(seconds=winner["eta"]))
    db.execute("""UPDATE jobs SET state='RESERVED', seller=%s, price=%s,
                  reserved=%s, bids=%s, next_action=%s WHERE id=%s""",
               (winner["id"], price, price, Jsonb(bids), due, jid))
    transfer(db, job, "RESERVE")
    event(db, jid, f'Buyer countered {winner["quote"]} → {price} · {price} credits reserved')
    return True


def close(db, jid, state, reason, bids):
    db.execute("UPDATE jobs SET state=%s,reason=%s,bids=%s,next_action=NULL WHERE id=%s",
               (state, reason, Jsonb(bids), jid))
    event(db, jid, reason)


def settle(db, job, simulated, actual=None):
    db.execute("""SELECT id FROM accounts WHERE id IN ('buyer',%s)
                  ORDER BY id FOR NO KEY UPDATE""", (job["seller"],))
    key = job["invoice_id"]
    if job["transport"] == "local":
        actual = RESPONSES[key].copy()
        if job["scenario"] == "wrong_total":
            actual["total_cents"] += 1
    checks = verify(ANSWERS[key], actual)
    late = clock(db, simulated) >= job["deadline_at"]
    if late:
        checks = []
    passed = bool(checks) and all(c["ok"] for c in checks)
    state = "PAID" if passed else "REFUNDED"
    reason = "All fields verified" if passed else ("Delivery expired" if late else "Field mismatch")
    recipient = job["seller"] if passed else "buyer"
    db.execute("""UPDATE jobs SET state=%s,reserved=0,next_action=NULL,delivery=%s,
                  reason=%s WHERE id=%s""", (state, Jsonb(checks), reason, job["id"]))
    db.execute("UPDATE accounts SET credits=credits+%s WHERE id=%s", (job["price"], recipient))
    transfer(db, job, "SETTLE", recipient)
    event(db, job["id"], f'{reason} · {job["price"]} credits {state.lower()}')
