"""Exercise both seller executables against the same one-page inbox."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
import time
import unittest


class ProgressTests(unittest.TestCase):
    def test_optional_progress_does_not_block_the_inbox(self):
        for command in ([sys.executable, "client.py"], ["node", "seller.mjs"]):
            with self.subTest(client=command[1]):
                self.check_seller(command)

    def check_seller(self, command):
        reports = []
        replies = []
        finished = Event()

        def assignment(prompt_id, job):
            payload = dict(
                assignment_id=job, report_processing=True,
                document="Example\nInvoice A\nTotal due USD 1.00",
            )
            return dict(id=prompt_id, kind="input", job_id=job, payload=payload)

        page = [
            assignment(1, "busy"),
            dict(id=2, job_id="next", kind="quote.request", payload={}),
            assignment(3, "closed"),
            assignment(4, "missing"),
            assignment(5, "slow"),
            assignment(6, "denied"),
        ]

        class Gateway(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def respond(self, status, value):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(value).encode())

            def do_GET(self):
                if self.path.endswith("/receipt"):
                    self.respond(200, dict(id="job", state="PAID", transfers=[1, 2]))
                elif reports:
                    finished.set()  # Node retries the inbox after an authorization error.
                else:
                    self.respond(200, page)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path.endswith("/processing"):
                    job = body["assignment_id"]
                    reports.append(job)
                    if job == "slow":
                        finished.wait(6)  # Never respond before the progress timeout.
                        return
                    self.respond({"busy": 503, "closed": 409, "missing": 404, "denied": 403}[job], {})
                else:
                    if self.path.endswith("/messages"):
                        replies.append((body["prompt_id"], body["type"]))
                    self.respond(200, {})

        with ThreadingHTTPServer(("127.0.0.1", 0), Gateway) as server:
            env = dict(PATH=os.environ["PATH"], AGENT_ID="test:North", TOKEN="test",
                       QUOTE="8", ETA="5", EXCHANGE_URL=f"http://127.0.0.1:{server.server_port}")
            with subprocess.Popen(command, cwd=Path(__file__).parent, env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as seller:
                try:
                    server.timeout = 0.1
                    deadline = time.monotonic() + 4
                    while time.monotonic() < deadline and seller.poll() is None:
                        server.handle_request()
                        if finished.is_set():
                            break
                finally:
                    finished.set()
                    seller.terminate()
        self.assertEqual(reports, ["busy", "closed", "missing", "slow", "denied"])
        self.assertEqual(replies, [(1, "delivery"), (2, "offer"), (5, "delivery")])
