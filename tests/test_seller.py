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
