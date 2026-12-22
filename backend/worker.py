import logging
import time

import psycopg

from backend.main import connect, initialize
from backend.market import advance


def tick(db, blocked):
    now = time.monotonic()
    for key in list(blocked):
        if blocked[key] <= now:
            del blocked[key]
    job = None
    try:
        with db.transaction():
            job = db.execute(
                """SELECT id FROM jobs WHERE next_action<=clock_timestamp()
                AND NOT (id=ANY(%s::uuid[])) ORDER BY next_action
                LIMIT 1 FOR UPDATE SKIP LOCKED""",
                (list(blocked),),
            ).fetchone()
            return advance(db, job["id"]) if job else False
    except (psycopg.OperationalError, psycopg.InterfaceError):
        raise
    except Exception:
        if not job:
            raise
        blocked[job["id"]] = time.monotonic() + 2
        logging.exception("Failed job %s, retrying after 2 seconds", job["id"])
        return True


if __name__ == "__main__":
    delay = 0.25
    blocked = {}
    while True:
        try:
            initialize()
            with connect() as db:
                db.autocommit = True
                while True:
                    if not tick(db, blocked):
                        time.sleep(0.2)
                    delay = 0.25
        except (psycopg.OperationalError, psycopg.InterfaceError):
            logging.warning("Worker disconnected, retrying in %s seconds", delay)
            time.sleep(delay)
            delay = min(delay * 2, 5)
