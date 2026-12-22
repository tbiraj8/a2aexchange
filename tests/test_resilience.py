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
            patch.object(worker, "advance", side_effect=fake_advance),
            patch.object(worker.time, "sleep"),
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
            patch.object(worker, "advance", return_value=False),
            patch.object(worker.time, "sleep", side_effect=sleeps.append),
        ):
            worker.run_worker(poll_interval=0.1, max_backoff=1.0, max_iterations=2)

        self.assertEqual(attempts["count"], 2)
        self.assertIn(0.1, sleeps)
