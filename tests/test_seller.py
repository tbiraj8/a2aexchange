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
