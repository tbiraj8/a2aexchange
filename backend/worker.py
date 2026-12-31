import os
import logging
import signal
import threading
import time

import psycopg

from backend.documents import PURGE_BATCH_SIZE, TRANSIENT_DB_ERRORS, purge_due
from backend.main import connect, initialize
from backend.market import advance

logger = logging.getLogger(__name__)


def _install_stop_handlers(stop_event: threading.Event):
    if threading.current_thread() is not threading.main_thread():
        return {}
    previous = {}

    def handle(_signum, _frame):
        stop_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        previous[sig] = signal.getsignal(sig)
        signal.signal(sig, handle)
    return previous


def _restore_signal_handlers(previous):
    for sig, handler in previous.items():
        signal.signal(sig, handler)


def run_worker(
    poll_interval: float = 0.2,
    max_backoff: float = 5.0,
    max_iterations: int | None = None,
):
    stop_event = threading.Event()
    previous_handlers = _install_stop_handlers(stop_event)
    try:
        backoff = poll_interval
        while os.getenv("MIGRATE_ON_STARTUP", "1") != "0" and not stop_event.is_set():
            try:
                initialize()
                break
            except TRANSIENT_DB_ERRORS as exc:
                logger.warning("Database unavailable during worker startup: %s", exc)
                stop_event.wait(backoff)
                backoff = min(backoff * 2, max_backoff)

        backoff = poll_interval
        skip_until = {}
        job_backoff = {}
        job_seen = {}
        purge_skip_until = {}
        purge_backoff = {}
        purge_seen = {}
        next_purge = 0
        iterations = 0
        while not stop_event.is_set() and (max_iterations is None or iterations < max_iterations):
            try:
                with connect() as db:
                    db.autocommit = True
                    backoff = poll_interval
                    while not stop_event.is_set() and (max_iterations is None or iterations < max_iterations):
                        iterations += 1
                        now = time.monotonic()
                        purge_skip_until = {uid: until for uid, until in purge_skip_until.items() if until > now}
                        for uid in [u for u, seen in purge_seen.items() if u not in purge_skip_until and now - seen > 600]:
                            purge_seen.pop(uid, None)
                            purge_backoff.pop(uid, None)
                        if now >= next_purge:
                            failed_uploads = []
                            skipped_uploads = []
                            progressed = 0
                            try:
                                progressed = purge_due(
                                    db,
                                    exclude_ids=tuple(purge_skip_until),
                                    failed_ids=failed_uploads,
                                    skipped_ids=skipped_uploads,
                                )
                            except TRANSIENT_DB_ERRORS:
                                raise
                            except Exception:
                                if db.closed or db.broken:
                                    raise
                                logger.exception("Upload cleanup failed")
                                next_purge = now + 60
                            else:
                                for uid in failed_uploads:
                                    delay = min(purge_backoff.get(uid, 0.5) * 2, 60.0)
                                    purge_backoff[uid] = delay
                                    purge_seen[uid] = now
                                    purge_skip_until[uid] = now + delay
                                if progressed >= PURGE_BATCH_SIZE:
                                    # Drain backlogs and step past poison batches immediately.
                                    next_purge = now
                                elif skipped_uploads:
                                    # Avoid spinning when expired rows are locked by other work.
                                    next_purge = now + max(poll_interval, 1.0)
                                else:
                                    next_purge = now + 60
                        skip_until = {jid: until for jid, until in skip_until.items() if until > now}
                        stale_after = max_backoff * 10
                        for jid in [j for j, seen in job_seen.items() if j not in skip_until and now - seen > stale_after]:
                            job_seen.pop(jid, None)
                            job_backoff.pop(jid, None)
                        claimed = []
                        try:
                            with db.transaction():
                                worked = advance(db, exclude_ids=tuple(skip_until), claimed=claimed)
                        except TRANSIENT_DB_ERRORS:
                            raise
                        except Exception:
                            if claimed:
                                failed_id = claimed[-1]
                                if failed_id in job_backoff:
                                    delay = min(job_backoff[failed_id] * 2, max_backoff)
                                else:
                                    delay = poll_interval
                                job_backoff[failed_id] = delay
                                now_fail = time.monotonic()
                                job_seen[failed_id] = now_fail
                                skip_until[failed_id] = now_fail + delay
                                logger.exception(
                                    "Worker failed while advancing job %s; backing off %.2fs",
                                    failed_id,
                                    delay,
                                )
                            else:
                                logger.exception("Worker failed while advancing job; continuing")
                                stop_event.wait(0.5)
                            continue
                        if worked and claimed:
                            succeeded_id = claimed[-1]
                            job_backoff.pop(succeeded_id, None)
                            job_seen.pop(succeeded_id, None)
                            skip_until.pop(succeeded_id, None)
                        if not worked and time.monotonic() < next_purge:
                            sleep_for = poll_interval
                            if skip_until:
                                sleep_for = max(0.0, min(poll_interval, min(skip_until.values()) - time.monotonic()))
                            stop_event.wait(sleep_for)
            except TRANSIENT_DB_ERRORS as exc:
                logger.warning("Worker database connection lost; reconnecting: %s", exc)
                stop_event.wait(backoff)
                backoff = min(backoff * 2, max_backoff)
                if max_iterations is not None:
                    iterations += 1
    finally:
        _restore_signal_handlers(previous_handlers)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_worker()
