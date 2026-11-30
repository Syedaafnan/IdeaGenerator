"""Hosted model proxy: key rotation, limits, secrets never leak. No network, mock transport only."""

from __future__ import annotations

import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from app.llm import ChatRequest, LLMClient, LLMError, LLMSettings
from app.main import create_app
from tests.conftest import FakeTime, make_fetcher

KEYS = ("secret-key-one-AAAA", "secret-key-two-BBBB", "secret-key-three-CCCC")
PROMPT = "UNIQUE-PROMPT-TEXT-12345 rate this idea"
GOOD = {
    "candidates": [{"content": {"parts": [{"text": '{"score": 3.5}'}]}}],
    "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 200},
}


def request(content: str = PROMPT, **kw: object) -> ChatRequest:
    body: dict[str, object] = {
        "messages": [
            {"role": "system", "content": "You score ideas."},
            {"role": "user", "content": content},
        ],
        **kw,
    }
    return ChatRequest.model_validate(body)


class Upstream:
    """Answers each call from a list of (status, body) and records who called."""

    def __init__(self, *answers: tuple[int, dict | None]) -> None:
        self.answers = list(answers)
        self.keys_used: list[str] = []
        self.requests: list[httpx.Request] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        self.keys_used.append(req.headers["x-goog-api-key"])
        status, body = self.answers.pop(0) if self.answers else (200, GOOD)
        return httpx.Response(status, json=body if body is not None else {})


def make(
    upstream: Upstream, keys: tuple[str, ...] = KEYS, **settings: object
) -> tuple[LLMClient, FakeTime]:
    fake = FakeTime()
    cfg = LLMSettings(keys=keys, **settings)  # type: ignore[arg-type]
    http = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    return LLMClient(http, cfg, clock=fake.clock), fake


async def test_success_builds_the_request_and_returns_text_tokens_and_cost() -> None:
    up = Upstream((200, GOOD))
    client, _ = make(up, price_in_per_million=0.5, price_out_per_million=2.0)
    reply = await client.chat(request(json=True, temperature=0.0))
    assert reply.text == '{"score": 3.5}'
    assert reply.model == "gemini-3.5-flash-lite"
    assert (reply.tokens_in, reply.tokens_out) == (1000, 200)
    assert reply.cost_usd == pytest.approx((1000 * 0.5 + 200 * 2.0) / 1_000_000)
    sent = up.requests[0]
    assert sent.url.host == "generativelanguage.googleapis.com"  # one fixed host
    assert sent.url.path == "/v1beta/models/gemini-3.5-flash-lite:generateContent"
    assert "key" not in sent.url.params  # the key goes in a header, never in the URL
    body = json.loads(sent.content)
    assert body["systemInstruction"]["parts"][0]["text"] == "You score ideas."
    assert body["contents"] == [{"role": "user", "parts": [{"text": PROMPT}]}]
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["temperature"] == 0.0


async def test_free_tier_costs_nothing_by_default() -> None:
    client, _ = make(Upstream((200, GOOD)))
    assert (await client.chat(request())).cost_usd == 0.0


async def test_quota_error_rotates_to_the_next_key_and_the_key_rests() -> None:
    up = Upstream((429, {}), (200, GOOD), (200, GOOD), (503, {}), (200, GOOD))
    client, fake = make(up)
    await client.chat(request())
    assert up.keys_used == [KEYS[0], KEYS[1]]
    await client.chat(request())  # key 1 is resting, so the working key is used first
    assert up.keys_used[2] == KEYS[1]
    fake.now += 61  # the rest is over, so key 1 is eligible again (after the current key)
    assert 0 in client._key_order()
    await client.chat(request())  # key 2 fails with 503, the next eligible key answers
    assert up.keys_used[3:] == [KEYS[1], KEYS[2]]


async def test_refused_key_rests_for_an_hour() -> None:
    up = Upstream((403, {}), (200, GOOD))
    client, fake = make(up)
    await client.chat(request())
    assert client._rest_until[0] == pytest.approx(fake.now + 3600)


async def test_server_error_moves_on_without_resting_the_key() -> None:
    up = Upstream((503, {}), (200, GOOD))
    client, fake = make(up)
    await client.chat(request())
    assert up.keys_used == [KEYS[0], KEYS[1]]
    assert client._rest_until[0] <= fake.now
    assert client.key_rotations == 1


async def test_all_keys_failing_gives_502_and_tries_each_key_once() -> None:
    up = Upstream((429, {}), (403, {}), (503, {}))
    client, _ = make(up)
    with pytest.raises(LLMError) as err:
        await client.chat(request())
    assert err.value.status_code == 502
    assert up.keys_used == list(KEYS)
    for key in KEYS:
        assert key not in err.value.message


async def test_every_key_resting_gives_502_without_calling_the_model() -> None:
    up = Upstream((429, {}), (429, {}), (429, {}))
    client, _ = make(up)
    with pytest.raises(LLMError):
        await client.chat(request())
    calls = len(up.requests)
    with pytest.raises(LLMError) as err:
        await client.chat(request())
    assert len(up.requests) == calls
    assert "resting" in err.value.message


async def test_no_keys_configured_gives_502() -> None:
    client, _ = make(Upstream(), keys=())
    with pytest.raises(LLMError) as err:
        await client.chat(request())
    assert err.value.status_code == 502
    assert "KEY1" in err.value.message


async def test_a_bad_request_is_not_retried_on_another_key() -> None:
    up = Upstream((400, {"error": {"message": "bad"}}))
    client, _ = make(up)
    with pytest.raises(LLMError) as err:
        await client.chat(request())
    assert len(up.requests) == 1
    assert "400" in err.value.message


async def test_empty_reply_gives_502() -> None:
    client, _ = make(Upstream((200, {"candidates": []})))
    with pytest.raises(LLMError) as err:
        await client.chat(request())
    assert err.value.status_code == 502


async def test_size_limit_stops_the_call_before_anything_is_sent() -> None:
    up = Upstream()
    client, _ = make(up, max_chars=100)
    with pytest.raises(LLMError) as err:
        await client.chat(request("x" * 200))
    assert err.value.status_code == 413
    assert up.requests == []


async def test_message_count_limit() -> None:
    up = Upstream()
    client, _ = make(up, max_messages=2)
    many = ChatRequest.model_validate(
        {"messages": [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}] * 2}
    )
    with pytest.raises(LLMError) as err:
        await client.chat(many)
    assert err.value.status_code == 413
    assert up.requests == []


async def test_rate_limit_per_minute_with_retry_after() -> None:
    up = Upstream()
    client, fake = make(up, rate_per_minute=2)
    await client.chat(request())
    await client.chat(request())
    with pytest.raises(LLMError) as err:
        await client.chat(request())
    assert err.value.status_code == 429
    assert int(err.value.headers["Retry-After"]) >= 1
    assert len(up.requests) == 2
    fake.now += 61
    await client.chat(request())  # a minute later it works again


async def test_keys_and_prompts_are_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    up = Upstream((429, {}), (403, {}), (503, {}))
    client, _ = make(up)
    with pytest.raises(LLMError):
        await client.chat(request())
    await make(Upstream((200, GOOD)))[0].chat(request())
    text = caplog.text
    for key in KEYS:
        assert key not in text
    assert "UNIQUE-PROMPT-TEXT" not in text
    assert '{"score"' not in text


def test_settings_from_environment() -> None:
    cfg = LLMSettings.from_env(
        {"KEY1": " a ", "KEY3": "c", "GEMINI_MODEL": "gemini-x", "LLM_RATE_PER_MINUTE": "5"}
    )
    assert cfg.keys == ("a", "c")
    assert cfg.model == "gemini-x"
    assert cfg.rate_per_minute == 5
    assert LLMSettings.from_env({}).model == "gemini-3.5-flash-lite"
    assert LLMSettings.from_env({}).keys == ()
    with pytest.raises(RuntimeError):
        LLMSettings.from_env({"LLM_MAX_CHARS": "lots"})


def test_settings_never_print_their_keys() -> None:
    cfg = LLMSettings(keys=KEYS)
    assert not any(key in repr(cfg) or key in str(cfg) for key in KEYS)


def api(up: Upstream, **settings: object) -> TestClient:
    llm, _ = make(up, KEYS, **settings)
    fetcher, _, _ = make_fetcher(lambda r: httpx.Response(200))
    return TestClient(create_app(fetcher=fetcher, llm=llm))


def test_api_contract_for_the_scorer() -> None:
    client = api(Upstream((200, GOOD)))
    body = {
        "messages": [
            {"role": "system", "content": "score"},
            {"role": "user", "content": "idea"},
        ],
        "temperature": 0.0,
        "json": True,
    }
    resp = client.post("/llm/chat", json=body)
    assert resp.status_code == 200
    data = resp.json()
    assert data["text"] == '{"score": 3.5}'
    assert data["model"] == "gemini-3.5-flash-lite"
    assert data["cost_usd"] == 0.0
    assert data["tokens_in"] == 1000


def test_api_errors_carry_a_detail_and_no_secrets() -> None:
    client = api(Upstream((403, {}), (429, {}), (500, {})))
    resp = client.post("/llm/chat", json={"messages": [{"role": "user", "content": "idea"}]})
    assert resp.status_code == 502
    assert "detail" in resp.json()
    for key in KEYS:
        assert key not in resp.text


def test_api_size_and_rate_limits_and_validation() -> None:
    client = api(Upstream(), max_chars=50, rate_per_minute=1)
    big = client.post("/llm/chat", json={"messages": [{"role": "user", "content": "x" * 80}]})
    assert big.status_code == 413
    assert "detail" in big.json()
    ok = client.post("/llm/chat", json={"messages": [{"role": "user", "content": "short"}]})
    assert ok.status_code == 200
    limited = client.post("/llm/chat", json={"messages": [{"role": "user", "content": "again"}]})
    assert limited.status_code == 429
    assert "retry-after" in limited.headers
    assert client.post("/llm/chat", json={"messages": []}).status_code == 422
    bad_role = {"messages": [{"role": "tool", "content": "x"}]}
    assert client.post("/llm/chat", json=bad_role).status_code == 422
    hot = {"messages": [{"role": "user", "content": "x"}], "temperature": 5}
    assert client.post("/llm/chat", json=hot).status_code == 422
