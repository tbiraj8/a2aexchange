import logging
import time

import psycopg

from backend.main import connect, initialize
from backend.market import advance

logger = logging.getLogger(__name__)
TRANSIENT_DB_ERRORS = (psycopg.OperationalError, psycopg.InterfaceError)


def run_worker(poll_interval: float = 0.2, max_backoff: float = 5.0):
    backoff = poll_interval
    while True:
        try:
            initialize()
            break
        except TRANSIENT_DB_ERRORS as exc:
            logger.warning("Database unavailable during worker startup: %s", exc)
            time.sleep(backoff)
            backoff = min(backoff * 2, max_backoff)

    backoff = poll_interval
    while True:
        try:
            with connect() as db:
                db.autocommit = True
                backoff = poll_interval
                while True:
                    try:
                        with db.transaction():
                            worked = advance(db)
                    except TRANSIENT_DB_ERRORS:
                        raise
                    except Exception:
                        logger.exception("Worker failed while advancing job; continuing")
                        time.sleep(0.5)
                        continue
                    if not worked:
                        time.sleep(poll_interval)
        except TRANSIENT_DB_ERRORS as exc:
            logger.warning("Worker database connection lost; reconnecting: %s", exc)
            time.sleep(backoff)
            backoff = min(backoff * 2, max_backoff)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_worker()
