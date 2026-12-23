"""Unit tests for backend.worker fault isolation and poison-pill backoff."""

from contextlib import nullcontext
import unittest
from unittest.mock import patch

try:
    import psycopg
    from backend import worker
except ModuleNotFoundError:  # pragma: no cover - local env without psycopg
    psycopg = None
    worker = None


class _FakeDB:
    def __init__(self):
        self.autocommit = False
        self.closed = False
        self.broken = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def transaction(self):
        return nullcontext()


@unittest.skipIf(worker is None, "psycopg not installed")
class WorkerResilienceTests(unittest.TestCase):
    def test_poison_pill_job_is_backed_off_without_starving_other_jobs(self):
        calls = []

        def fake_advance(db, *, exclude_ids=(), claimed=None):
            calls.append(tuple(exclude_ids))
            if "poison" not in exclude_ids:
                claimed.append("poison")
                raise RuntimeError("deterministic failure")
            claimed.append("healthy")
            return True

        with (
            patch.object(worker, "initialize"),
            patch.object(worker, "connect", return_value=_FakeDB()),
            patch.object(worker, "purge_due", return_value=0),
            patch.object(worker, "advance", side_effect=fake_advance),
            patch.object(worker.threading.Event, "wait", return_value=False),
        ):
            worker.run_worker(poll_interval=0.2, max_backoff=1.0, max_iterations=2)

        self.assertEqual(calls[0], ())
        self.assertEqual(calls[1], ("poison",))

    def test_transient_db_error_reconnects_with_backoff(self):
        sleeps = []
        attempts = {"count": 0}

        def fake_connect():
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise psycopg.OperationalError("connection dropped")
            return _FakeDB()

        with (
            patch.object(worker, "initialize"),
            patch.object(worker, "connect", side_effect=fake_connect),
            patch.object(worker, "purge_due", return_value=0),
            patch.object(worker, "advance", return_value=False),
            patch.object(worker.threading.Event, "wait", side_effect=lambda s: sleeps.append(s) or False),
        ):
            worker.run_worker(poll_interval=0.1, max_backoff=1.0, max_iterations=2)

        self.assertEqual(attempts["count"], 2)
        self.assertIn(0.1, sleeps)

    def test_purge_due_backs_off_failed_uploads_and_drains_full_batches(self):
        calls = []

        def fake_purge(db, *, exclude_ids=(), failed_ids=None):
            calls.append(tuple(exclude_ids))
            if len(calls) == 1:
                failed_ids.extend([f"poison-{i}" for i in range(worker.PURGE_BATCH_SIZE)])
                return worker.PURGE_BATCH_SIZE
            return 1

        with (
            patch.object(worker, "initialize"),
            patch.object(worker, "connect", return_value=_FakeDB()),
            patch.object(worker, "purge_due", side_effect=fake_purge),
            patch.object(worker, "advance", return_value=False),
            patch.object(worker.threading.Event, "wait", return_value=False),
        ):
            worker.run_worker(poll_interval=0.2, max_backoff=1.0, max_iterations=2)

        self.assertEqual(calls[0], ())
        self.assertEqual(len(calls[1]), worker.PURGE_BATCH_SIZE)

    def test_purge_due_propagates_transient_db_error_when_conn_not_closed(self):
        from backend import documents

        class _BrokenSelectDB(_FakeDB):
            def execute(self, sql, params=()):
                class _Cursor:
                    def fetchall(self):
                        return [{"id": "upload-1", "buyer_account": "a:buyer"}]

                    def fetchone(self):
                        return (1,)

                return _Cursor()

        with (
            patch.object(documents, "erase", side_effect=psycopg.OperationalError("reset")),
            self.assertRaises(psycopg.OperationalError),
        ):
            documents.purge_due(_BrokenSelectDB())
