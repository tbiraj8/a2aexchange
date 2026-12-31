"""Transactional seller inbox. Callers hold the job row lock, never a network socket."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from backend.routing import history, rank_offers
from backend.registry import award_permission, discover
from backend.market import SELLERS, clock, close, event, reserve, settle
from backend.policies import ranked

NAMES = {sid: name for sid, name, *_ in SELLERS}


def ask(db, job, recipient, kind, end, **payload):
    db.execute(
        """INSERT INTO prompts(job_id,recipient,kind,payload,expires_at)
                  VALUES (%s,%s,%s,%s,%s)""",
        (job["id"], recipient, kind, Jsonb(payload), end),
    )
    job["next_action"] = end
    db.execute(
        "UPDATE jobs SET next_action=%s,bids=%s WHERE id=%s", (end, Jsonb(job["bids"]), job["id"])
    )
    event(db, job["id"], f"Exchange → {recipient} · {kind}")


def invite(db, job):
    end = min(job["deadline_at"], job["created_at"] + timedelta(seconds=5))
    buyer = job["buyer_account"]
    sellers = (
        list(NAMES)
        if buyer == "buyer"
        else [row["id"] for row in discover(db, buyer.split(":")[0], job["skill"])]
    )
    if job["probe_seller"]:
        if job["probe_seller"] not in sellers:
            raise HTTPException(409, "Seller must be online, allowed and have free capacity")
        sellers = [job["probe_seller"]]
    if not sellers:
        close(db, job["id"], "UNMATCHED", "No available sellers", [])
        job.update(state="UNMATCHED", reason="No available sellers", next_action=None)
    for seller in sellers:
        ask(
            db,
            job,
            seller,
            "quote.request",
            end,
            skill=job["skill"],
            deadline=job["deadline_at"].isoformat(),
        )


def counter(db, job):
    now = clock(db, None)
    remaining = (job["deadline_at"] - now).total_seconds()
    available = [bid for bid in job["bids"] if "counter" not in bid]
    for bid in available:
        bid["expired"] = bid["expires"] <= now.timestamp()
    if job["buyer_account"] == "buyer":
        eligible = ranked(available, job["budget"], remaining)
    else:
        active = {s["id"] for s in discover(db, job["buyer_account"].split(":")[0], job["skill"])}
        for bid in available:
            if bid["id"] not in active:
                bid["reason"] = "Seller unavailable"
        eligible = rank_offers(
            [b for b in available if b["id"] in active], job["budget"], remaining,
            job["routing"], history(db, job), job["weights"],
        )
    if not eligible:
        close(db, job["id"], "UNMATCHED", "No acceptable offer", job["bids"])
        return
    bid = eligible[0]
    if "score" in bid:
        event(db, job["id"], f'{job["routing"]} · {bid["id"]} scored {bid["score"]} '
              f'with {bid["paid"]} paid of {bid["samples"]} prior awards')
    bid["counter"] = bid["quote"] - 1
    bid["reason"] = "Awaiting response"
    end = min(
        job["deadline_at"],
        now + timedelta(seconds=3),
        datetime.fromtimestamp(bid["expires"], timezone.utc),
    )
    ask(db, job, bid["id"], "counter", end, credits=bid["counter"])


def timeout(db, job):
    if job["state"] == "RESERVED":
        # No recorded fixture may stand in for an absent external delivery.
        settle(db, job, None)
        return
    for bid in job["bids"]:
        if bid["reason"] == "Awaiting response":
            bid["reason"] = "Counter expired"
    counter(db, job)


def handle(db, job, prompt, reply):
    sid, kind = prompt["recipient"], prompt["kind"]
    now = clock(db, None)
    if not job["next_action"] or now >= min(job["next_action"], prompt["expires_at"]):
        raise HTTPException(409, "Prompt closed")
    if (
        reply["type"]
        != {"quote.request": "offer", "counter": "decision", "award": "ack", "input": "delivery"}[
            kind
        ]
    ):
        raise HTTPException(409, "Unexpected reply")
    if kind in ("award", "input") and (
        job["state"] != "RESERVED"
        or sid != job["seller"]
        or reply["assignment_id"] != str(job["assignment_id"])
    ):
        raise HTTPException(409, "Invalid assignment")
    event(db, job["id"], f"{sid} → Exchange · {reply['type']}")
    if kind == "quote.request":
        job["bids"].append(
            dict(
                id=sid,
                name=NAMES.get(sid, sid.split(":")[-1]),
                quote=reply["credits"],
                eta=reply["eta"],
                expires=now.timestamp() + 10,
                reason="Reviewing",
            )
        )
        if (
            len(job["bids"])
            == db.execute(
                "SELECT count(*) AS n FROM prompts WHERE job_id=%s AND kind='quote.request'",
                (job["id"],),
            ).fetchone()["n"]
        ):
            counter(db, job)
        else:
            db.execute("UPDATE jobs SET bids=%s WHERE id=%s", (Jsonb(job["bids"]), job["id"]))
    elif kind == "counter":
        bid = next(b for b in job["bids"] if b["id"] == sid)
        blocked = award_permission(db, job, sid, bid["counter"]) if reply["accept"] else None
        now = clock(db, None)
        if blocked == "Seller unavailable":
            bid["reason"] = blocked
            counter(db, job)
            return
        if blocked:
            close(db, job["id"], "UNFUNDED", blocked, job["bids"])
            return
        if (
            not reply["accept"]
            or now >= prompt["expires_at"]
            or (job["deadline_at"] - now).total_seconds() < bid["eta"]
        ):
            bid["reason"] = "Declined" if not reply["accept"] else "No longer feasible"
            counter(db, job)
            return
        bid["reason"] = "Accepted"
        if reserve(db, job, bid, now):
            assignment = uuid4()
            db.execute(
                """UPDATE jobs SET assignment_id=%s, (ack_ms, refund_ms, target_pct) =
                   (SELECT ack_ms, refund_ms, target_pct FROM principals WHERE account=buyer_account)
                   WHERE id=%s""",
                (assignment, job["id"]),
            )
            ask(
                db,
                job,
                sid,
                "award",
                job["deadline_at"],
                assignment_id=str(assignment),
                credits=job["price"],
                skill=job["skill"],
            )
    elif kind == "award":
        source = db.execute(
            "SELECT document,buyer_account FROM invoices WHERE id=%s", (job["invoice_id"],)
        ).fetchone()
        payload = ({"private_input": True} if source["buyer_account"]
                   else {"document": source["document"]})
        ask(
            db,
            job,
            sid,
            "input",
            job["deadline_at"],
            assignment_id=reply["assignment_id"],
            **payload,
            **({"report_processing": True} if job["buyer_account"] != "buyer" else {}),
        )
    else:
        settle(db, job, None, reply["result"])
