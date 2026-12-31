from datetime import timedelta

from psycopg.types.json import Jsonb

from backend.tasks import TASKS
from backend.policies import answers, responses, SELLERS, negotiate, verify


def event(db, jid, message):
    db.execute("INSERT INTO events(job_id,message) VALUES (%s,%s)", (jid, message))


def transfer(db, job, phase, recipient=None):
    reserve = f"reserve/{job['id']}"
    source, dest = (reserve, recipient) if recipient else (job["buyer_account"], reserve)
    db.execute("""INSERT INTO transfers(job_id,phase,source,destination,amount)
                  VALUES (%s,%s,%s,%s,%s)""",
               (job["id"], phase, source, dest, job["price"]))


def clock(db, simulated):
    return simulated or db.execute("SELECT clock_timestamp() AS t").fetchone()["t"]


def advance(db, jid=None, simulated=None, *, exclude_ids=(), claimed=None):
    # Claim one action per transaction. Tests may supply a controlled clock.
    if jid:
        job = db.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE", (jid,)).fetchone()
        if not job or not job["next_action"]:
            raise ValueError("Job missing or already closed")
    elif exclude_ids:
        job = db.execute("""SELECT * FROM jobs WHERE next_action <= clock_timestamp()
                            AND NOT (id = ANY(%s))
                            ORDER BY next_action LIMIT 1 FOR UPDATE SKIP LOCKED""",
                         (list(exclude_ids),)).fetchone()
        if not job:
            return False
    else:
        job = db.execute("""SELECT * FROM jobs WHERE next_action <= clock_timestamp()
                            ORDER BY next_action LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
        if not job:
            return False
    if claimed is not None:
        claimed.append(job["id"])
    now = clock(db, simulated)
    if job["review_until"]:
        if now < job["review_until"]:
            return False
        settle(db, job, simulated)
        return True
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
                         WHERE id=%s AND credits >= %s""", (price, job["buyer_account"], price)).rowcount:
        close(db, jid, "UNFUNDED", "Insufficient buyer credits", bids)
        return False
    due = (job["deadline_at"] if job["scenario"] == "expired" or job["transport"] == "inbox"
           else now + timedelta(seconds=winner["eta"]))
    db.execute("""UPDATE jobs SET state='RESERVED', reserved_at=clock_timestamp(), seller=%s, price=%s,
                  reserved=%s, bids=%s, next_action=%s WHERE id=%s""",
               (winner["id"], price, price, Jsonb(bids), due, jid))
    transfer(db, job, "RESERVE")
    event(db, jid, f'Buyer countered {winner["quote"]} → {price} · {price} credits reserved')
    return True


def close(db, jid, state, reason, bids):
    db.execute("UPDATE jobs SET state=%s,reason=%s,bids=%s,next_action=NULL WHERE id=%s",
               (state, reason, Jsonb(bids), jid))
    event(db, jid, reason)


def settle(db, job, simulated, actual=None, *, decision=None, reviewer=None, reason=None, suspended=False):
    """The caller holds the job lock, including during review and expiry."""
    if job["state"] != "RESERVED":
        raise ValueError("Settlement requires an active reserve")
    db.execute("""SELECT id FROM accounts WHERE id IN (%s,%s)
                  ORDER BY id FOR NO KEY UPDATE""", (job["buyer_account"],job["seller"]))
    if suspended:
        passed = False
        checks = job["delivery"] or []
        reason = "Workspace suspended by operator"
    elif job["review_until"]:
        expired = clock(db, simulated) >= job["review_until"]
        if not expired and decision is None:
            return
        passed = not expired and decision == "accept"
        checks = job["delivery"]
        if expired:
            reason = "Review expired"
        else:
            db.execute("UPDATE jobs SET reviewed_by=%s, review_reason=%s WHERE id=%s",
                       (reviewer, reason, job["id"]))
            reason = "Review accepted" if passed else "Review rejected"
    else:
        key = job["invoice_id"]
        if job["transport"] == "local":
            actual = responses()[key].copy()
            if job["scenario"] == "wrong_total":
                actual["total_cents"] += 1
        if actual is None and job["transport"] == "inbox":
            # Expiry has no submission to verify. Workers never need answer keys.
            checks = []
        elif job["buyer_account"] == "buyer":
            checks = verify(answers()[key], actual)
        else:
            checks = TASKS[job["skill"]].check(key, actual, job["verification"])
        now = clock(db, simulated)
        late = now >= job["deadline_at"]
        if late:
            checks = []
        passed = bool(checks) and all(c["ok"] for c in checks)
        if passed and job["verification"] == "review":
            until = now + timedelta(seconds=TASKS[job["skill"]].review_seconds)
            db.execute("""UPDATE jobs SET delivery=%s,review_until=%s,next_action=%s,
                          reason='Review required' WHERE id=%s""",
                       (Jsonb(checks), until, until, job["id"]))
            event(db, job["id"], "Review required · credits remain reserved")
            return
        reason = "All fields verified" if passed else ("Delivery expired" if late else "Field mismatch")
    state = "PAID" if passed else "REFUNDED"
    recipient = job["seller"] if passed else job["buyer_account"]
    db.execute("""UPDATE jobs SET state=%s,reserved=0,next_action=NULL,delivery=%s,
                  reason=%s WHERE id=%s""", (state, Jsonb(checks), reason, job["id"]))
    db.execute("UPDATE accounts SET credits=credits+%s WHERE id=%s", (job["price"], recipient))
    transfer(db, job, "SETTLE", recipient)
    event(db, job["id"], f'{reason} · {job["price"]} credits {state.lower()}')
