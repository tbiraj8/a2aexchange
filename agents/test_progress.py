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
        times = {}
        started = time.monotonic()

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
                    times[job] = time.monotonic() - started
                    reports.append(job)
                    if job == "slow":
                        finished.wait(15)  # Never respond before the progress timeout.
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
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as seller:
                try:
                    server.timeout = 0.1
                    # Give subprocess startup its own budget. Measure the stalled
                    # report separately so a longer startup cannot mask a blocked inbox.
                    while time.monotonic() - started < 10 and seller.poll() is None:
                        server.handle_request()
                        if finished.is_set() or time.monotonic() - started > times.get("slow", 10) + 2:
                            break
                finally:
                    finished.set()
                    status = seller.poll()
                    if status is None:
                        seller.terminate()
                    _, stderr = seller.communicate(timeout=3)
        version = subprocess.check_output([command[0], "--version"], text=True).strip()
        # The child receives only synthetic data. Omit its test token and local URL.
        error = stderr.decode(errors="replace").replace(env["TOKEN"], "***").replace(env["EXCHANGE_URL"], "<gateway>")
        diagnostic = f"{version}, exit before cleanup={status}, times={times}, stderr={error[-500:]}"
        self.assertEqual(reports, ["busy", "closed", "missing", "slow", "denied"], diagnostic)
        self.assertEqual(replies, [(1, "delivery"), (2, "offer"), (5, "delivery")], diagnostic)
        self.assertLess(times["denied"] - times["slow"], 2, diagnostic)
