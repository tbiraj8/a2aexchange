import asyncio
import json
import sys

import httpx
import pytest

from backend.compare_providers import compare, evaluate, main, summary
from backend.extractors import Provider, Result, configure, extract
from backend.policies import ANSWERS


OPENAI = Provider("openai", "model-a", "private-a", (100, 400))
GEMINI = Provider("gemini", "model-b", "private-b", (200, 500))
FIELDS = dict(ANSWERS["demo-01"], abstain=False)


def completion(fields):
    return {
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(fields)}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10},
    }


def candidate(fields):
    return {
        "candidates": [
            {"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(fields)}]}}
        ],
        "usageMetadata": {"promptTokenCount": 80, "totalTokenCount": 100},
    }


def run(handler, **kwargs):
    async def execute():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await compare(client, [OPENAI, GEMINI], 1, **kwargs)

    return asyncio.run(execute())


def test_routing_is_blind_and_reuses_the_failed_attempt():
    hosts = []

    def handler(req):
        hosts.append(req.url.host)
        payload = json.loads(req.content)
        assert "demo-01" not in req.content.decode()
        assert '"total_cents":1734' not in req.content.decode()
        assert "private" not in str(req.url)
        if req.url.host == "api.openai.com":
            assert req.headers["Authorization"] == "Bearer private-a"
            assert "x-goog-api-key" not in req.headers
            assert payload["store"] is False
            assert payload["messages"][1]["content"].startswith("Maple Wire")
            return httpx.Response(200, json=completion(dict(FIELDS, total_cents=1735)))
        assert req.headers["x-goog-api-key"] == "private-b"
        assert "Authorization" not in req.headers
        assert payload["contents"][0]["parts"][0]["text"].startswith("Maple Wire")
        return httpx.Response(200, json=candidate(FIELDS))

    report = run(handler, budget=11, deadline=30, live=True)
    assert hosts == ["api.openai.com", "generativelanguage.googleapis.com"]
    assert report["calls"] == 2
    assert report["routed"] == report["direct"]["openai"]
    assert report["routed"]["outcomes"] == {"mismatch": 1}
    assert report["routed"]["refunded_credits"] == 7
    assert report["routed"]["estimated_nanodollars"] == 14000
    assert report["routed"]["estimated_nanodollars_per_success"] is None
    assert report["direct"]["gemini"]["estimated_nanodollars_per_success"] == 26000
    assert all(value not in json.dumps(report) for value in ("private", "Maple Wire", "INV-1001"))


def test_recorded_and_unmatched_runs_never_send_invoices():
    def forbidden(_):
        pytest.fail("unexpected network call")

    report = run(forbidden, budget=11, deadline=20)
    assert report["calls"] == 0
    assert report["routed"]["outcomes"] == {"late": 1}
    assert report["direct"]["gemini"]["paid_credits"] == 10
    report = run(forbidden, budget=7, deadline=60, live=True)
    assert report["routed"]["failed"]
    assert report["routed"]["attempted"] == report["calls"] == 0


def test_deadline_filters_slow_offer_before_calling():
    def handler(req):
        assert req.url.host == "generativelanguage.googleapis.com"
        return httpx.Response(200, json=candidate(FIELDS))

    report = run(handler, budget=11, deadline=15, live=True)
    assert report["calls"] == 1
    assert report["routed"]["paid_credits"] == 10


@pytest.mark.parametrize(
    "provider,body,status",
    [
        (OPENAI, completion(dict(FIELDS, total_cents=True)), "malformed"),
        (GEMINI, candidate(dict(FIELDS, total_cents="1734")), "malformed"),
        (GEMINI, candidate(dict(FIELDS, abstain=True)), "abstained"),
        (OPENAI, {"choices": [{"message": {"refusal": "no"}}]}, "abstained"),
        (GEMINI, {"candidates": [{"finishReason": "MAX_TOKENS"}]}, "incomplete"),
        (OPENAI, {"choices": []}, "malformed"),
    ],
)
def test_invalid_or_abstained_responses_cannot_pay(provider, body, status):
    async def execute():
        transport = httpx.MockTransport(lambda _: httpx.Response(200, json=body))
        async with httpx.AsyncClient(transport=transport) as client:
            return await extract(client, provider, "invoice", 30)

    result = asyncio.run(execute())
    assert result.status == status
    assert result.fields is None


def test_provider_errors_are_redacted_and_do_not_undercount_cost():
    def handler(req):
        if req.url.host == "api.openai.com":
            raise httpx.ReadTimeout("private request content")
        return httpx.Response(429, text="private response content")

    report = run(handler, budget=11, deadline=30, live=True)
    assert "private" not in json.dumps(report)
    assert report["routed"]["outcomes"] == {"timeout": 1}
    assert report["direct"]["gemini"]["outcomes"] == {"http_429": 1}
    good = evaluate("demo-01", OPENAI, 7, Result("delivered", 10, FIELDS, (5, 4)), 30)
    mixed = summary([good, *report["routed"]["attempts"]])
    assert mixed["correct_on_time"] == 1
    assert mixed["estimated_nanodollars_per_success"] is None


def test_live_configuration_fails_before_any_requests(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "private")
    monkeypatch.setenv("OPENAI_MODEL", "model-a")
    monkeypatch.delenv("OPENAI_NANODOLLARS_PER_TOKEN", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(sys, "argv", ["compare", "--live"])
    with pytest.raises(SystemExit) as info:
        asyncio.run(main())
    assert info.value.code == 2
    monkeypatch.setenv("OPENAI_NANODOLLARS_PER_TOKEN", "100,200")
    assert configure("openai").rates == (100, 200)
    assert "private" not in repr(configure("openai"))


def test_local_model_uses_loopback_schema_and_no_credentials(monkeypatch):
    monkeypatch.setenv("OLLAMA_MODEL", "local:small")
    monkeypatch.setenv("OLLAMA_API_KEY", "unused")

    def handler(req):
        assert str(req.url) == "http://127.0.0.1:11434/api/chat"
        assert "authorization" not in req.headers and "unused" not in req.content.decode()
        assert json.loads(req.content)["format"]["additionalProperties"] is False
        return httpx.Response(200, json=dict(done=True, done_reason="stop",
            message=dict(content=json.dumps(FIELDS)), prompt_eval_count=10, eval_count=5))

    async def run_local():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await extract(client, configure("ollama"), "invoice", 30)

    result = asyncio.run(run_local())
    assert result.fields == ANSWERS["demo-01"] and result.tokens == (10, 5)


def test_live_comparison_only_configures_ollama_on_request(monkeypatch):
    from backend import compare_providers

    names = []

    async def fake_compare(client, providers, *args):
        names.extend(p.name for p in providers)
        return {"routed": {"failed": False}}

    monkeypatch.setattr(compare_providers, "compare", fake_compare)
    for prefix in ("OPENAI", "GEMINI"):
        monkeypatch.setenv(prefix + "_MODEL", "test")
        monkeypatch.setenv(prefix + "_API_KEY", "example")
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    monkeypatch.setattr(sys, "argv", ["compare", "--live"])
    assert asyncio.run(main()) == 0
    assert names == ["openai", "gemini"]
    names.clear()
    monkeypatch.setenv("OLLAMA_MODEL", "library/llama3.2:latest")
    monkeypatch.setattr(sys, "argv", ["compare", "--live", "--ollama"])
    assert asyncio.run(main()) == 0
    assert names == ["openai", "gemini", "ollama"]


def test_ollama_rejects_invalid_models_and_incomplete_responses(monkeypatch):
    from backend.extractors import decode

    for name in ("", "a" * 101, "/bad", "a//b", "a:", "../model", "a b"):
        monkeypatch.setenv("OLLAMA_MODEL", name)
        with pytest.raises(ValueError):
            configure("ollama")
    for data in (dict(done=False), dict(done=True, done_reason="length")):
        assert decode("ollama", data) == ("incomplete", None)
    assert decode("ollama", dict(error="model not found")) == ("error", None)


def test_extractor_bounds_response_size(monkeypatch):
    from backend import extractors

    monkeypatch.setenv("OLLAMA_MODEL", "local:small")
    chunks_read = 0

    class _LargeStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            nonlocal chunks_read
            for _ in range(100):
                chunks_read += 1
                yield b"a" * 32768

    def handler(req):
        return httpx.Response(200, stream=_LargeStream())

    async def run_big():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await extract(client, configure("ollama"), "invoice", 30)

    assert asyncio.run(run_big()).status == "malformed"
    assert chunks_read < 100
