"""Competing sellers and a replayed standalone purchase in a disposable workspace."""

from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

import httpx


def purchase(url, token, invoice="demo-01", limit=1):
    command = [sys.executable, "-I", "agents/interop/buyer.py", "--message-id", str(uuid4()),
               "--invoice", invoice, "--budget", "10", "--deadline", "60", "--max-attempts", str(limit)]

    def run():
        result = subprocess.run(command, env={"EXCHANGE_URL": url, "TOKEN": token},
                                capture_output=True, text=True, timeout=80)
        if result.returncode not in (0, 1) or not result.stdout:
            raise RuntimeError("Standalone buyer failed: " + result.stderr)
        return json.loads(result.stdout)

    start = time.monotonic()
    trade = run()
    elapsed = round((time.monotonic() - start) * 1000)
    if run() != trade:
        raise RuntimeError("Restarted buyer received a different receipt")
    return trade, elapsed


def check(api, owner, stage, models, stack):
    model = models[0] if models else None

    def call(path, key, body=None):
        response = api.request("GET" if body is None else "POST", path, json=body,
                               headers={"Authorization": "Bearer " + key})
        return response.raise_for_status().json()

    buyer = call("/registry", owner, {"name": "buyer", "role": "buyer"})["token"]
    journal = stage / "attempts.sqlite"
    url = str(api.base_url).rstrip("/")
    processes = []
    quotes = {"primary": 8, "rival": 9}
    if not model:
        # Exercise the real refund and retry path in CI without inference.
        quotes["faulty"] = 6
    for name, quote in quotes.items():
        seller = call("/registry", owner, {"name": name, "role": "seller"})
        env = dict(EXCHANGE_URL=url, TOKEN=seller["token"], AGENT_ID=seller["account"],
                   QUOTE=str(quote), ETA="20", FLOOR=str(quote - 1))
        if name == "faulty":
            env["WRONG_TOTAL"] = "1"
        if model and name == "primary":
            env.update(EXTRACTOR="ollama", OLLAMA_MODEL=model, SELLER_JOURNAL=str(journal))
        process = stack.enter_context(subprocess.Popen(
            [sys.executable, "client.py"], cwd=stage, env=env, stdout=subprocess.DEVNULL,
        ))
        stack.callback(process.terminate)
        processes.append(process)

    end = time.monotonic() + 15
    while len(call("/directory", buyer)) != len(quotes):
        if time.monotonic() >= end or any(p.poll() is not None for p in processes):
            raise RuntimeError("All sellers must be online")
        time.sleep(0.25)

    trade, elapsed = purchase(url, buyer, limit=1 if model else 2)
    if not model:
        first, last = trade["attempts"]
        failed = call(f"/jobs/{first}/receipt", buyer)
        if (failed["seller"] != "market:faulty" or failed["state"] != "REFUNDED"
                or failed["price"] != 5 or last != trade["job"]):
            raise RuntimeError("Expected the first seller to refund five credits")
    job = trade["job"]
    offers = call(f"/tasks/{job}", buyer)["metadata"]["offers"]
    if {b["id"]: b["quote"] for b in offers} != {"market:primary": 8, "market:rival": 9}:
        raise RuntimeError("Expected two competing quotes")
    if trade["seller"] != "market:primary" or trade["price"] != 7:
        raise RuntimeError("Expected primary to win at seven credits")
    receipt = call(f"/jobs/{job}/receipt", buyer)
    statement = call("/operations/statement", owner)
    reconciliation = call("/operations/reconciliation", owner)
    outcome = trade["outcome"]
    jobs = 1 if model else 2
    if (outcome not in ("PAID", "REFUNDED") or len(receipt["transfers"]) != 2
            or len(statement["movements"]) != 2 * jobs or not statement["reconciled"]
            or statement["held_credits"] or statement["available_credits"] != (93 if outcome == "PAID" else 100)
            or not reconciliation["ok"] or reconciliation["jobs_checked"] != jobs):
        raise RuntimeError("Expected a reconciled purchase with no outstanding hold")
    metrics = None
    if model:
        with closing(sqlite3.connect(journal.as_uri() + "?mode=ro", uri=True)) as db:
            attempts = db.execute("SELECT id, reply IS NOT NULL FROM attempts").fetchall()
            if attempts != [(receipt["assignment_id"], 1)]:
                raise RuntimeError(f"{outcome}: model did not finish before settlement")
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT provider, status, elapsed_ms, input_tokens, output_tokens "
                "FROM extraction_metrics WHERE assignment_id=?", (receipt["assignment_id"],)
            ).fetchone()
            if row:
                metrics = dict(row)
        if not metrics:
            raise RuntimeError("Expected one completed local extraction for the awarded assignment")
    print(json.dumps(dict(**trade, extractor="ollama" if model else "recorded", model=model,
                          offers=offers, inference=metrics, elapsed_ms=elapsed, replay_verified=True,
                          available=statement["available_credits"], held=0, reconciled=True), indent=2))
    if outcome != "PAID":
        raise SystemExit("Extraction failed verification. Full refund confirmed.")


def run(check_trade, models):
    for model in models:
        try:
            with httpx.Client(base_url="http://127.0.0.1:11434", trust_env=False) as local:
                local.post("/api/show", json={"name": model}).raise_for_status()
                # Load weights before the buyer starts the delivery clock.
                local.post("/api/generate", json={"model": model, "stream": False},
                           timeout=120).raise_for_status()
        except httpx.HTTPError:
            raise SystemExit("Start local Ollama and install the selected OLLAMA_MODEL first.") from None
    port = int(os.getenv("TRADE_TEST_PORT", "5198"))
    env = dict(os.environ, EXCHANGE_PORT=str(port))
    compose = ["docker", "compose", "-p", "a2a-trade-" + uuid4().hex, "-f", "compose.sandbox.yaml"]
    with ExitStack() as stack:
        stack.callback(subprocess.run, compose + ["down", "-v"], env=env, check=True)
        subprocess.run(compose + ["up", "-d", "--build", "--wait"], env=env, check=True, stdout=sys.stderr)
        owner = subprocess.check_output(
            compose + ["exec", "-T", "gateway", "python", "-m", "backend.registry", "market"],
            env=env, text=True,
        ).strip()
        stage = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        # Give seller processes only the client and adapter, never verifier fixtures.
        shutil.copy("agents/client.py", stage)
        (stage / "backend").mkdir()
        shutil.copy("backend/extractors.py", stage / "backend")
        api = stack.enter_context(httpx.Client(base_url=f"http://127.0.0.1:{port}/api",
                                              headers={"A2A-Version": "1.0"}, trust_env=False))
        check_trade(api, owner, stage, models, stack)


if __name__ == "__main__":
    model = os.getenv("OLLAMA_MODEL") or None
    run(check, [model] if model else [])
