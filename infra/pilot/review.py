"""Loopback reviewer dashboard. AWS mode uses the operator's own IAM session."""

import argparse
import hmac
import html
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time
import threading
from urllib.parse import parse_qs, urlsplit

from infra.pilot.intake import MAX_BYTES, submit

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "frontend/dist-hosted"
STATES = ("new", "contacted", "interviewed", "declined")


class Local:
    def __init__(self, database):
        self.db = sqlite3.connect(database, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS applications (identity TEXT PRIMARY KEY, data TEXT)")

    def save(self, item):
        with self.db:
            self.purge()
            self.db.execute("INSERT OR IGNORE INTO applications VALUES (?, ?)",
                            (item["identity"], json.dumps(item)))

    def purge(self):
        self.db.execute("DELETE FROM applications WHERE json_extract(data,'$.expires') <= ?",
                        (int(time.time()),))

    def rows(self):
        with self.db:
            self.purge()
            return [json.loads(row[0]) for row in self.db.execute("SELECT data FROM applications")]

    def change(self, item, status):
        with self.db:
            if status == "delete":
                self.db.execute("DELETE FROM applications WHERE identity=?", (item["identity"],))
            else:
                self.db.execute("UPDATE applications SET data=? WHERE identity=?",
                                (json.dumps(dict(item, status=status)), item["identity"]))


class Remote:
    def __init__(self, table):
        import boto3
        self.table = boto3.resource("dynamodb", region_name="us-east-1").Table(table)

    def rows(self):
        result, options = [], {}
        while True:
            page = self.table.scan(**options)
            result.extend(item for item in page["Items"] if item["expires"] > time.time())
            if "LastEvaluatedKey" not in page:
                return result
            options["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def change(self, item, status):
        options = dict(Key={"identity": item["identity"]},
                       ConditionExpression="#ref = :ref AND #state = :old",
                       ExpressionAttributeNames={"#ref": "reference", "#state": "status"},
                       ExpressionAttributeValues={":ref": item["reference"], ":old": item["status"]})
        if status == "delete":
            self.table.delete_item(**options)
        else:
            options["ExpressionAttributeValues"][":next"] = status
            self.table.update_item(**options, UpdateExpression="SET #state = :next")


def dashboard(rows, token):
    counts = " · ".join(f"{state.title()} {sum(r['status'] == state for r in rows)}" for state in STATES)
    cards = []
    for row in sorted(rows, key=lambda r: -r["created"]):
        data = {key: html.escape(str(value)) for key, value in row.items()}
        buttons = "".join(f'<button name="status" value="{state}">{state.title()}</button>'
                          for state in STATES if state != data["status"])
        date = time.strftime("%Y-%m-%d", time.gmtime(int(row["created"])))
        cards.append(f"""<article><small>{date} · {data['role']} · {data['status']}</small>
          <h2>{data['name']} · {data['organization']}</h2>
          <p>{data['email']} · {data['profile']}</p><p>{data['note']}</p>
          <form method="post"><input type="hidden" name="csrf" value="{token}">
          <input type="hidden" name="reference" value="{data['reference']}">{buttons}
          <details><summary>Remove application</summary>
          <button name="status" value="delete">Permanently delete this application</button></details>
          </form></article>""")
    return f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <title>Pilot applications</title><style>body{{font:16px/1.55 system-ui;background:#f9f9f6;color:#19192b;
    max-width:780px;margin:5vh auto;padding:0 20px}}article{{padding:24px;background:white;border:1px solid #ddd;
    border-radius:16px;margin:18px 0;overflow-wrap:anywhere}}small{{color:#5138b8;text-transform:uppercase}}
    h2{{margin:8px 0}}button{{padding:9px 14px;margin:4px;border:0;background:#eeedf6;color:#43299c;
    border-radius:8px;cursor:pointer}}details{{margin-top:14px}}</style><h1>Pilot applications</h1>
    <p>{counts}</p><p>Review only. Changing status sends no email and grants no access.</p>
    {''.join(cards) or '<p>No applications yet.</p>'}"""


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def send(self, code, body=b"", content="text/plain"):
        self.send_response(code)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", content)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if code == 303:
            self.send_header("Location", "/review")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        if self.headers.get("Host") != self.server.host:
            return False
        if self.command == "POST" and self.headers.get("Origin") != "http://" + self.server.host:
            return False
        if self.path == "/review":
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", "")).get("pilot_review")
            except CookieError:
                return False
            return cookie is not None and hmac.compare_digest(cookie.value.encode(), self.server.token.encode())
        return isinstance(self.server.store, Local)

    def do_GET(self):
        with self.server.lock:
            self.get_request()

    def get_request(self):
        if self.path == "/review/" + self.server.token and self.headers.get("Host") == self.server.host:
            self.send_response(303)
            self.send_header("Set-Cookie", f"pilot_review={self.server.token}; HttpOnly; SameSite=Strict; Path=/review")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Location", "/review")
            self.end_headers()
            return
        if not self.allowed():
            return self.send(403)
        if self.path == "/review":
            return self.send(200, dashboard(self.server.store.rows(), self.server.token).encode(), "text/html")
        route = urlsplit(self.path).path
        if route == "/favicon.ico":
            return self.send(200, (SITE / "favicon.ico").read_bytes(), "image/svg+xml")
        if route == "/openapi.json":
            return self.send(200, (SITE / "openapi.json").read_bytes(), "application/json")
        if route in ("/developers", "/api-reference", "/developer-portal", "/", "/demo", "/quickstart", "/protocol", "/about", "/security", "/how-it-works", "/benchmarks"):
            return self.send(200, (SITE / ((route[1:] or "index") + ".html")).read_bytes(), "text/html")
        file = (SITE / route.lstrip("/")).resolve()
        if file.parent == SITE / "assets" and file.is_file():
            return self.send(200, file.read_bytes(), {".css": "text/css", ".js": "text/javascript",
                                                      ".woff2": "font/woff2", ".svg": "image/svg+xml"}[file.suffix])
        self.send(404)

    def do_POST(self):
        with self.server.lock:
            self.post_request()

    def post_request(self):
        if not self.allowed():
            return self.send(403)
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or len(length) > 5 or int(length) > MAX_BYTES:
            return self.send(413)
        raw = self.rfile.read(int(length))
        if self.path == "/applications" and self.headers.get_content_type() == "application/json":
            return self.send(submit(raw, self.server.store.save), b"{}", "application/json")
        if self.path != "/review":
            return self.send(404)
        fields = parse_qs(raw.decode(errors="replace"))
        status = fields.get("status", [""])[0]
        if fields.get("csrf") != [self.server.token] or status not in (*STATES, "delete"):
            return self.send(403)
        for item in self.server.store.rows():
            if fields.get("reference") == [item["reference"]]:
                self.server.store.change(item, status)
                return self.send(303)
        self.send(404)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--temporary", action="store_true", help="Use a disposable in-memory database")
    mode.add_argument("--table", help="AWS table name for review only. Default is local SQLite.")
    parser.add_argument("--port", type=int, default=5190)
    args = parser.parse_args()
    os.umask(0o077)
    if args.table:
        store = Remote(args.table)
    elif args.temporary:
        store = Local(":memory:")
    else:
        folder = ROOT / "private-study"
        folder.mkdir(exist_ok=True)
        store = Local(folder / "applications.sqlite")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.lock = threading.Lock()
        server.store = store
        server.host = f"127.0.0.1:{server.server_port}"
        server.token = secrets.token_urlsafe()
        if not args.table:
            print(f"Local test site http://{server.host}/#pilot")
        print(f"Private reviewer link http://{server.host}/review/{server.token}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
