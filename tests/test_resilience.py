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
        waits = []

        def fake_purge(db, *, exclude_ids=(), failed_ids=None, skipped_ids=None):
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
            patch.object(worker.threading.Event, "wait", side_effect=lambda s: waits.append(s) or False),
        ):
            worker.run_worker(poll_interval=0.2, max_backoff=1.0, max_iterations=2)

        self.assertEqual(calls[0], ())
        self.assertEqual(len(calls[1]), worker.PURGE_BATCH_SIZE)
        # First pass drained a full batch of failed uploads; second pass runs immediately.
        self.assertEqual(len(waits), 1)

    def test_purge_due_locked_batch_backs_off_without_hot_loop(self):
        calls = []
        waits = []

        def fake_purge(db, *, exclude_ids=(), failed_ids=None, skipped_ids=None):
            calls.append(tuple(exclude_ids))
            skipped_ids.extend([f"locked-{i}" for i in range(worker.PURGE_BATCH_SIZE)])
            return 0

        with (
            patch.object(worker, "initialize"),
            patch.object(worker, "connect", return_value=_FakeDB()),
            patch.object(worker, "purge_due", side_effect=fake_purge),
            patch.object(worker, "advance", return_value=False),
            patch.object(worker.threading.Event, "wait", side_effect=lambda s: waits.append(s) or False),
        ):
            worker.run_worker(poll_interval=0.2, max_backoff=1.0, max_iterations=2)

        self.assertEqual(calls, [()])
        self.assertEqual(len(waits), 2)
        self.assertTrue(all(w > 0 for w in waits))

    def test_purge_due_returns_progressed_count_and_tracks_skipped_rows(self):
        from backend import documents

        class _LockedRowsDB(_FakeDB):
            def execute(self, sql, params=()):
                class _Cursor:
                    def fetchall(self):
                        return [{"id": f"upload-{i}", "buyer_account": "a:buyer"} for i in range(documents.PURGE_BATCH_SIZE)]

                    def fetchone(self):
                        return None

                return _Cursor()

        failed = []
        skipped = []
        with patch.object(documents, "erase") as erase_mock:
            progressed = documents.purge_due(_LockedRowsDB(), failed_ids=failed, skipped_ids=skipped)

        self.assertEqual(progressed, 0)
        self.assertEqual(failed, [])
        self.assertEqual(len(skipped), documents.PURGE_BATCH_SIZE)
        erase_mock.assert_not_called()

    def test_worker_stop_handler_sets_event_and_restores_signals(self):
        import signal
        import threading

        event = threading.Event()
        before = signal.getsignal(signal.SIGTERM)
        previous = worker._install_stop_handlers(event)
        try:
            handler = signal.getsignal(signal.SIGTERM)
            self.assertNotEqual(handler, before)
            handler(signal.SIGTERM, None)
            self.assertTrue(event.is_set())
        finally:
            worker._restore_signal_handlers(previous)
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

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

    def test_individual_retries_expire_and_reset_after_success(self):
        schedule = worker._Retries(initial=1, maximum=3, retention=10)
        self.assertEqual(schedule.fail("a", 0), 1)
        self.assertEqual(schedule.pending(0), {"a": 1})
        self.assertEqual(schedule.pending(1), {})
        self.assertEqual(schedule.fail("a", 1), 2)
        self.assertEqual(schedule.fail("a", 3), 3)
        self.assertEqual(schedule.fail("b", 4), 1)
        self.assertEqual(schedule.pending(5), {"a": 6})
        schedule.clear("a")
        self.assertEqual(schedule.fail("a", 6), 1)
        self.assertEqual(schedule.pending(17), {})
        self.assertEqual(schedule.fail("b", 17), 1)

    def test_startup_retries_then_reconnects_and_resumes_processing(self):
        delays = []
        with (
            patch.dict(worker.os.environ, MIGRATE_ON_STARTUP="1"),
            patch.object(worker, "initialize", side_effect=[psycopg.OperationalError(), None]),
            patch.object(worker, "connect", side_effect=[_FakeDB(), _FakeDB()]) as connect,
            patch.object(worker, "purge_due", side_effect=[psycopg.OperationalError(), 0]),
            patch.object(worker, "advance", side_effect=[RuntimeError(), False]) as advance,
            patch.object(worker.threading.Event, "wait", side_effect=delays.append),
        ):
            worker.run_worker(poll_interval=0.1, max_iterations=4)
        self.assertEqual(connect.call_count, 2)
        self.assertEqual(advance.call_count, 2)
        self.assertEqual(delays[:3], [0.1, 0.1, 0.5])

    def test_cleanup_failure_defers_purge_but_broken_connection_propagates(self):
        db = _FakeDB()
        schedule = worker._Retries(1, 60, 600)
        with patch.object(worker, "purge_due", side_effect=RuntimeError("cleanup")):
            self.assertEqual(worker._purge(db, schedule, 10, 0.2), 70)
            db.broken = True
            with self.assertRaisesRegex(RuntimeError, "cleanup"):
                worker._purge(db, schedule, 10, 0.2)

    def test_job_disconnect_does_not_penalize_job(self):
        schedule = worker._Retries(1, 60, 600)

        def disconnect(db, *, claimed, exclude_ids):
            claimed.append("a")
            raise psycopg.OperationalError()

        with patch.object(worker, "advance", side_effect=disconnect):
            with self.assertRaises(psycopg.OperationalError):
                worker._advance_job(_FakeDB(), schedule, {})
        self.assertEqual(schedule.pending(0), {})
