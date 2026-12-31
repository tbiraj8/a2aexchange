import os
import logging
import signal
import threading
import time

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


class _Retries:
    """Keep per-item backoff across reconnects, dropping old failures after inactivity."""

    def __init__(self, initial, maximum, retention):
        self.initial = initial
        self.maximum = maximum
        self.retention = retention
        self.failures = {}

    def fail(self, key, now):
        previous = self.failures.get(key)
        delay = min(previous[1] * 2, self.maximum) if previous else self.initial
        self.failures[key] = (now, delay)
        return delay

    def clear(self, key):
        self.failures.pop(key, None)

    def pending(self, now):
        deadlines = {}
        for key, (last, delay) in list(self.failures.items()):
            if last + delay > now:
                deadlines[key] = last + delay
            elif now - last > self.retention:
                self.clear(key)
        return deadlines


def _purge(db, retries, now, poll_interval):
    """Return the next cleanup time. Each upload has its own transaction."""
    failed, skipped = [], []
    try:
        progressed = purge_due(
            db, exclude_ids=tuple(retries.pending(now)), failed_ids=failed, skipped_ids=skipped
        )
    except TRANSIENT_DB_ERRORS:
        raise
    except Exception:
        if db.closed or db.broken:
            raise
        logger.exception("Upload cleanup failed")
        return now + 60
    for key in failed:
        retries.fail(key, now)
    if progressed >= PURGE_BATCH_SIZE:
        return now
    if skipped:
        return now + max(poll_interval, 1.0)
    return now + 60


def _advance_job(db, retries, pending):
    """Return the idle delay override, or None when no job was due."""
    claimed = []
    try:
        with db.transaction():
            worked = advance(db, exclude_ids=tuple(pending), claimed=claimed)
    except TRANSIENT_DB_ERRORS:
        raise
    except Exception:
        if not claimed:
            logger.exception("Worker failed before claiming a job")
            return 0.5
        key = claimed[-1]
        delay = retries.fail(key, time.monotonic())
        logger.exception("Worker failed while advancing job %s; backing off %.2fs", key, delay)
        return 0
    if worked and claimed:
        retries.clear(claimed[-1])
    return 0 if worked else None


def _initialize(stop_event, poll_interval, max_backoff):
    backoff = poll_interval
    while os.getenv("MIGRATE_ON_STARTUP", "1") != "0" and not stop_event.is_set():
        try:
            initialize()
            return
        except TRANSIENT_DB_ERRORS as exc:
            logger.warning("Database unavailable during worker startup: %s", exc)
            stop_event.wait(backoff)
            backoff = min(backoff * 2, max_backoff)


def run_worker(
    poll_interval: float = 0.2,
    max_backoff: float = 5.0,
    max_iterations: int | None = None,
):
    stop_event = threading.Event()
    previous_handlers = _install_stop_handlers(stop_event)
    try:
        _initialize(stop_event, poll_interval, max_backoff)
        jobs = _Retries(poll_interval, max_backoff, max_backoff * 10)
        uploads = _Retries(1.0, 60.0, 600)
        next_purge = 0
        backoff = poll_interval
        iterations = 0

        def running():
            return not stop_event.is_set() and (max_iterations is None or iterations < max_iterations)

        while running():
            try:
                with connect() as db:
                    db.autocommit = True
                    backoff = poll_interval
                    while running():
                        iterations += 1
                        now = time.monotonic()
                        if now >= next_purge:
                            next_purge = _purge(db, uploads, now, poll_interval)
                        pending = jobs.pending(now)
                        delay = _advance_job(db, jobs, pending)
                        if delay is None:
                            now = time.monotonic()
                            wake = min(now + poll_interval, next_purge, *pending.values())
                            delay = wake - now
                        if delay > 0:
                            stop_event.wait(delay)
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
