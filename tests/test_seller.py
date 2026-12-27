import sqlite3
import stat
import httpx
from agents import client
from backend import extractors


def test_replayed_page_and_out_of_order_commits(monkeypatch):
    monkeypatch.setattr(client, "AGENT", "A")
    pages = iter([list(range(2, 52)), list(range(2, 52)), [1]])

    def read(req):
        return httpx.Response(200, json=[{"id": n} for n in next(pages)])

    with httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(read)) as session:
        assert [p["id"] for p in client.poll_messages(session)] == list(range(2, 52))
        assert list(client.poll_messages(session)) == [{"id": 1}]


def test_live_adapter_only_called_on_input_and_replays_saved_reply(tmp_path, monkeypatch):
    monkeypatch.setenv("SELLER_JOURNAL", str(tmp_path / "state.sqlite"))
    monkeypatch.setenv("EXTRACTOR", "openai")
    monkeypatch.setenv("OPENAI_MODEL", "example")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    calls = []

    async def fake_extract(session, provider, document, deadline):
        calls.append(document)
        return extractors.Result(
            "delivered", 1, dict(vendor="Example", invoice_id="A", total_cents=12)
        )

    monkeypatch.setattr(extractors, "extract", fake_extract)
    payload = {"assignment_id": "assignment"}
    assert client.answer(dict(kind="award", payload=payload))["type"] == "ack"
    assert not calls
    prompt = dict(
        kind="input",
        payload={**payload, "document": "invoice"},
        expires_at="2099-01-01T00:00:00+00:00",
    )
    first = client.answer(prompt)
    assert client.answer(prompt) == first
    assert calls == ["invoice"]
    with sqlite3.connect(tmp_path / "state.sqlite") as db:
        assert db.execute("SELECT * FROM extraction_metrics").fetchall() == [
            ("assignment", "openai", "delivered", 1, None, None)
        ]


def test_live_journal_closes_connection_sets_0600_and_skips_incomplete_attempt(
    tmp_path, monkeypatch
):
    journal_path = tmp_path / "journal.sqlite"
    monkeypatch.setenv("SELLER_JOURNAL", str(journal_path))
    monkeypatch.setenv("EXTRACTOR", "openai")
    monkeypatch.setenv("OPENAI_MODEL", "example")
    monkeypatch.setenv("OPENAI_API_KEY", "test")

    opened = []
    real_connect = sqlite3.connect

    class TrackingConnection(sqlite3.Connection):
        closed = False

        def close(self):
            self.closed = True
            super().close()

    def tracked_connect(path):
        conn = real_connect(path, factory=TrackingConnection)
        opened.append(conn)
        return conn

    monkeypatch.setattr(client.sqlite3, "connect", tracked_connect)

    calls = []

    async def fake_extract(session, provider, document, deadline):
        calls.append(document)
        return extractors.Result(
            "delivered", 1, dict(vendor="Example", invoice_id="A", total_cents=12)
        )

    monkeypatch.setattr(extractors, "extract", fake_extract)
    # Seed an interrupted attempt (reply=NULL) with overly broad permissions.
    seed = real_connect(journal_path)
    seed.execute("CREATE TABLE attempts (id TEXT PRIMARY KEY, reply TEXT)")
    seed.execute("INSERT INTO attempts VALUES (?, NULL)", ("interrupted",))
    seed.commit()
    seed.close()
    journal_path.chmod(0o644)

    prompt = dict(
        kind="input",
        payload={"assignment_id": "interrupted", "document": "invoice"},
        expires_at="2099-01-01T00:00:00+00:00",
    )
    assert client.answer(prompt) is None
    assert not calls
    assert stat.S_IMODE(journal_path.stat().st_mode) == 0o600
    assert opened and all(conn.closed for conn in opened)


def test_cloud_seller_declines_without_retrieving_private_text(monkeypatch, tmp_path):
    monkeypatch.setattr(client, "AGENT", "seller")
    monkeypatch.setenv("SELLER_JOURNAL", str(tmp_path / "attempts.sqlite"))
    monkeypatch.setenv("EXTRACTOR", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setenv("GEMINI_MODEL", "test")
    monkeypatch.delenv("ALLOW_UPLOADS", raising=False)
    prompt = dict(kind="input", id=1, job_id="abc", payload=dict(private_input=True, assignment_id="xyz", report_processing=True))
    monkeypatch.setattr(client, "poll_messages", lambda _: [prompt])
    sent = []

    def handler(req):
        if req.method == "POST":
            assert req.url.path == "/jobs/abc/messages"
            sent.append(req.content)
            return httpx.Response(200, json={})
        assert req.url.path == "/jobs/abc/receipt"
        return httpx.Response(200, json={})

    with httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(handler)) as session:
        client.serve(session, max_iterations=1)
    assert len(sent) == 1 and b'"result":{}' in sent[0]


def test_private_inference_records_usage_without_saving_input_or_reply(tmp_path, monkeypatch):
    path = tmp_path / "private.sqlite"
    monkeypatch.setenv("SELLER_JOURNAL", str(path))
    monkeypatch.setenv("EXTRACTOR", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "example")

    async def extract(session, provider, document, deadline):
        assert document == "private invoice"
        return extractors.Result(
            "delivered", 400, dict(vendor="Private vendor", invoice_id="A", total_cents=12), (20, 9)
        )

    monkeypatch.setattr(extractors, "extract", extract)
    prompt = dict(
        kind="input",
        payload=dict(assignment_id="one", private_input=True, document="private invoice"),
        expires_at="2099-01-01T00:00:00+00:00",
    )
    assert client.answer(prompt)["result"]["vendor"] == "Private vendor"
    assert client.answer(prompt) is None
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM attempts").fetchall() == [("one", None)]
        assert db.execute("SELECT * FROM extraction_metrics").fetchall() == [
            ("one", "ollama", "delivered", 400, 20, 9)
        ]


def test_dynamic_quote_charges_for_recent_compute_and_pending_work(tmp_path, monkeypatch):
    path = tmp_path / "cost.sqlite"
    monkeypatch.setenv("SELLER_JOURNAL", str(path))
    monkeypatch.setenv("QUOTE", "6")
    monkeypatch.setenv("ETA", "3")
    monkeypatch.delenv("DYNAMIC_PRICING", raising=False)
    assert client.quote_terms(2) == dict(quote=6, eta=3)
    monkeypatch.setenv("DYNAMIC_PRICING", "yes")
    assert client.quote_terms() == dict(quote=6, eta=3)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE extraction_metrics(elapsed_ms INTEGER)")
        db.executemany("INSERT INTO extraction_metrics VALUES (?)", [(60000,)] + [(5500,)] * 8)
    assert client.quote_terms(2) == dict(quote=9, eta=21)
