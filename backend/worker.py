import logging
import time

import psycopg

from backend.main import connect, initialize
from backend.market import advance

logger = logging.getLogger(__name__)
TRANSIENT_DB_ERRORS = (psycopg.OperationalError, psycopg.InterfaceError)


def run_worker(
    poll_interval: float = 0.2,
    max_backoff: float = 5.0,
    max_iterations: int | None = None,
):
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
    skip_until = {}
    job_backoff = {}
    iterations = 0
    while max_iterations is None or iterations < max_iterations:
        try:
            with connect() as db:
                db.autocommit = True
                backoff = poll_interval
                while max_iterations is None or iterations < max_iterations:
                    iterations += 1
                    now = time.monotonic()
                    skip_until = {jid: until for jid, until in skip_until.items() if until > now}
                    claimed = []
                    try:
                        with db.transaction():
                            worked = advance(db, exclude_ids=tuple(skip_until), claimed=claimed)
                    except TRANSIENT_DB_ERRORS:
                        raise
                    except Exception:
                        if claimed:
                            failed_id = claimed[-1]
                            delay = min(
                                job_backoff.get(failed_id, poll_interval) * 2,
                                max_backoff,
                            )
                            job_backoff[failed_id] = delay
                            skip_until[failed_id] = time.monotonic() + delay
                            logger.exception(
                                "Worker failed while advancing job %s; backing off %.2fs",
                                failed_id,
                                delay,
                            )
                        else:
                            logger.exception("Worker failed while advancing job; continuing")
                            time.sleep(0.5)
                        continue
                    if claimed:
                        succeeded_id = claimed[-1]
                        job_backoff.pop(succeeded_id, None)
                        skip_until.pop(succeeded_id, None)
                    if not worked:
                        sleep_for = poll_interval
                        if skip_until:
                            sleep_for = max(0.0, min(poll_interval, min(skip_until.values()) - time.monotonic()))
                        time.sleep(sleep_for)
        except TRANSIENT_DB_ERRORS as exc:
            logger.warning("Worker database connection lost; reconnecting: %s", exc)
            time.sleep(backoff)
            backoff = min(backoff * 2, max_backoff)
            if max_iterations is not None:
                iterations += 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_worker()
