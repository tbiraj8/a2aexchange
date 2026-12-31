"""Run the standalone Node clients offline against synthetic HTTP responses."""

import os
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ("agents/seller.mjs", "backend/starters/seller.ts")


def run_client(script, mock):
    return subprocess.run(
        ["node", "--input-type=module", "-e", mock + f'\nawait import("./{script}");'],
        cwd=ROOT,
        env=dict(PATH=os.environ["PATH"], AGENT_ID="demo:North", TOKEN="synthetic"),
        capture_output=True, text=True, timeout=4,
    )


class NodeSellerTests(unittest.TestCase):
    def test_permanent_heartbeat_failure_stops_without_retry(self):
        for status in (401, 403, 404, 409):
            with self.subTest(status=status):
                result = run_client(SCRIPTS[0], f"""
                    globalThis.fetch = async () => {{
                      console.log("heartbeat");
                      return new Response(null, {{status: {status}}});
                    }};
                """)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout.splitlines(), ["heartbeat"])
                self.assertIn(f"HTTP {status}", result.stderr)

    def test_long_retry_hint_caps_at_five_minutes(self):
        for script in SCRIPTS:
            with self.subTest(script=script):
                result = run_client(script, """
                    import timers from "node:timers/promises";
                    import { syncBuiltinESMExports } from "node:module";
                    timers.setTimeout = ms => process.exit(ms === 300000 ? 0 : 2);
                    globalThis.setTimeout = (_, ms) => timers.setTimeout(ms);
                    syncBuiltinESMExports();
                    globalThis.fetch = async () => new Response(null, {
                      status: 429, headers: {"Retry-After": "999999999999"}
                    });
                """)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_crlf_document_delivers_expected_fields(self):
        for script in SCRIPTS:
            with self.subTest(script=script):
                result = run_client(script, r"""
                    globalThis.fetch = async (url, options) => {
                      if (url.endsWith("/heartbeat")) return Response.json({});
                      if (options.method === "GET") return Response.json([{
                        id: 1, job_id: "job", kind: "input",
                        payload: {assignment_id: "a", document: "Example\r\nInvoice I-1\r\nTotal due USD 2.30"}
                      }]);
                      const fields = JSON.parse(options.body).result;
                      process.exit(fields.vendor === "Example" && fields.invoice_id === "I-1" &&
                                   fields.total_cents === 230 ? 0 : 2);
                    };
                """)
                self.assertEqual(result.returncode, 0, result.stderr)
