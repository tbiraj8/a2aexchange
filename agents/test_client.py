"""Unit tests for reference seller client pagination and 5xx retry behavior."""

import importlib
import os
import sys
import unittest
from unittest.mock import patch

try:
    import httpx
except ModuleNotFoundError:  # pragma: no cover - local env without httpx
    httpx = None


def _load_client():
    env = {"AGENT_ID": "S01", "QUOTE": "6", "ETA": "45", "FLOOR": "5"}
    with patch.dict(os.environ, env, clear=False):
        if "client" in sys.modules:
            return importlib.reload(sys.modules["client"])
        agents_dir = os.path.dirname(os.path.abspath(__file__))
        if agents_dir not in sys.path:
            sys.path.insert(0, agents_dir)
        return importlib.import_module("client")


@unittest.skipIf(httpx is None, "httpx not installed")
class ClientResilienceTests(unittest.TestCase):
    def test_poll_messages_pages_past_fifty_and_stops_on_non_increasing_id(self):
        mod = _load_client()
        seen_after = []

        def handler(request):
            after = int(request.url.params.get("after", "0"))
            seen_after.append(after)
            if after == 0:
                return httpx.Response(
                    200,
                    json=[{"id": i, "job_id": "j", "kind": "quote.request", "payload": {}} for i in range(1, 51)],
                )
            return httpx.Response(
                200,
                json=[{"id": 51, "job_id": "j", "kind": "quote.request", "payload": {}}],
            )

        with httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(handler)) as http:
            prompts = list(mod.poll_messages(http))
        self.assertEqual(len(prompts), 51)
        self.assertEqual(seen_after, [0, 50])

        # Non-increasing cursor must terminate instead of looping forever.
        def stuck_handler(request):
            return httpx.Response(200, json=[{"id": 1} for _ in range(50)])

        with httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(stuck_handler)) as http:
            self.assertEqual(list(mod.poll_messages(http)), [{"id": 1}])

    def test_serve_retries_5xx_and_raises_4xx(self):
        mod = _load_client()
        calls = {"n": 0}
        sleeps = []

        def handler_5xx(request):
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(503)
            return httpx.Response(200, json=[])

        with (
            httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(handler_5xx)) as http,
            patch.object(mod.time, "sleep", side_effect=sleeps.append),
        ):
            mod.serve(http, max_iterations=2)
        self.assertEqual(calls["n"], 2)
        self.assertIn(0.5, sleeps)

        def handler_4xx(request):
            return httpx.Response(403)

        with (
            httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(handler_4xx)) as http,
            self.assertRaises(httpx.HTTPStatusError),
        ):
            mod.serve(http, max_iterations=1)
