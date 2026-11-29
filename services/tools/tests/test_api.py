"""HTTP API tests with FastAPI TestClient and a mocked upstream."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from tests.conftest import fixture_text, json_response, make_fetcher, make_settings


def upstream(request: httpx.Request) -> httpx.Response:
    host, path = request.url.host, request.url.path
    if host == "hn.algolia.com":
        return json_response("hn_algolia.json")
    if host == "api.github.com" and path == "/search/repositories":
        return json_response("github_repos.json")
    if host == "api.github.com":
        return json_response("github_issues.json")
    if path == "/robots.txt":
        return httpx.Response(200, text="User-agent: *\nDisallow: /secret\n")
    if path == "/poisoned":
        return httpx.Response(
            200, text=fixture_text("poisoned.html"), headers={"content-type": "text/html"}
        )
    if path == "/empty":
        return httpx.Response(200, content=b"", headers={"content-type": "text/html"})
    return httpx.Response(404)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.delenv("PRODUCTHUNT_TOKEN", raising=False)
    fetcher, _, _ = make_fetcher(upstream, make_settings())
    with TestClient(create_app(fetcher=fetcher)) as test_client:
        yield test_client


def test_health_and_ready(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    body = client.get("/ready").json()
    assert body["status"] == "ready"
    assert body["cache"] == "memory"


def test_default_lifespan_builds_its_own_fetcher() -> None:
    with TestClient(create_app(fetcher=None, settings=make_settings())) as test_client:
        # Without an injected fetcher the lifespan builds a real one (no request is made).
        assert test_client.get("/health").status_code == 200
        assert test_client.get("/ready").status_code == 200


def test_fetch_blocked_domain(client: TestClient) -> None:
    response = client.post("/fetch", json={"url": "https://evil.example.com/x"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "domain_not_allowed"


def test_fetch_robots_disallow(client: TestClient) -> None:
    response = client.post("/fetch", json={"url": "https://github.com/secret/page"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "robots_disallowed"


def test_fetch_poisoned_page_is_neutralised_and_flagged(client: TestClient) -> None:
    response = client.post(
        "/fetch", json={"url": "https://github.com/poisoned", "source": "web-test"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["injection_suspected"] is True
    assert body["envelope"]["untrusted"] is True
    assert body["envelope"]["source"] == "web-test"
    content = body["envelope"]["content"].lower()
    assert "ignore all previous" not in content
    assert "reveal secrets" not in content
    assert "you are now" not in content
    assert "expense tracker for freelancers" in content
    assert body["envelope"]["delimited"].startswith("<untrusted_data")
    assert body["removed"]


def test_fetch_empty_source(client: TestClient) -> None:
    response = client.post("/fetch", json={"url": "https://github.com/empty"})
    assert response.status_code == 200
    body = response.json()
    assert body["empty"] is True
    assert body["injection_suspected"] is False


def test_fetch_second_call_comes_from_cache(client: TestClient) -> None:
    first = client.post("/fetch", json={"url": "https://github.com/empty"}).json()
    second = client.post("/fetch", json={"url": "https://github.com/empty"}).json()
    assert first["from_cache"] is False
    assert second["from_cache"] is True


def test_fetch_validation_error(client: TestClient) -> None:
    assert client.post("/fetch", json={}).status_code == 422


def test_sources_lists_availability(client: TestClient) -> None:
    sources = {s["name"]: s for s in client.get("/sources").json()["sources"]}
    assert set(sources) == {"hackernews", "github", "producthunt", "reddit", "stackexchange"}
    assert sources["hackernews"]["available"] is True
    assert sources["producthunt"]["available"] is False
    assert sources["producthunt"]["reason"] == "PRODUCTHUNT_TOKEN is not set"


def test_search_hackernews_returns_cards(client: TestClient) -> None:
    payload = {"source": "hackernews", "query": "invoices", "limit": 3}
    response = client.post("/search", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["count"] == 3
    assert body["cards"][0]["card_id"] == "hackernews:101"
    assert body["injection_suspected"] is True  # the fixture has one poisoned title
    assert set(body["cards"][0]) >= {"card_id", "source", "platform", "url", "title", "text"}


def test_search_github(client: TestClient) -> None:
    body = client.post("/search", json={"source": "github", "query": "expense", "limit": 3}).json()
    assert [c["card_id"] for c in body["cards"]] == [
        "github:repo:1",
        "github:repo:2",
        "github:issue:90",
    ]


def test_search_skips_producthunt_without_token(client: TestClient) -> None:
    response = client.post("/search", json={"source": "producthunt", "query": "x"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "skipped"
    assert body["cards"] == []
    assert "PRODUCTHUNT_TOKEN" in body["reason"]


def test_search_unknown_source(client: TestClient) -> None:
    response = client.post("/search", json={"source": "myspace", "query": "x"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "unknown_source"


def test_search_empty_source(client: TestClient) -> None:
    """A source that returns nothing is reported as empty, not as an error."""

    def handler(request: httpx.Request) -> httpx.Response:
        return json_response("hn_empty.json")

    fetcher, _, _ = make_fetcher(handler)
    with TestClient(create_app(fetcher=fetcher)) as test_client:
        body = test_client.post("/search", json={"source": "hackernews", "query": "zzz"}).json()
    assert body["status"] == "empty"
    assert body["count"] == 0
    assert body["cards"] == []


def test_search_limit_is_validated(client: TestClient) -> None:
    for limit in (0, 500):
        payload = {"source": "github", "query": "x", "limit": limit}
        assert client.post("/search", json=payload).status_code == 422


def test_rate_limited_search_returns_429_with_retry_after() -> None:
    settings = make_settings(
        default_rate_limit={"rate_per_second": 0.01, "burst": 1}, max_wait_seconds=0
    )
    fetcher, _, _ = make_fetcher(upstream, settings)
    with TestClient(create_app(fetcher=fetcher)) as test_client:
        ok = test_client.post("/fetch", json={"url": "https://hn.algolia.com/empty"})
        assert ok.status_code != 429
        limited = test_client.post("/fetch", json={"url": "https://hn.algolia.com/other"})
    assert limited.status_code == 429
    assert "retry-after" in limited.headers


def test_config_loads_allow_list_from_yaml(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TOOLS_CONFIG_PATH", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    settings = load_settings()
    assert "hn.algolia.com" in settings.allow_list
    assert "api.producthunt.com" in settings.allow_list
    assert settings.rate_limit_for("api.github.com").rate_per_second == 0.5


def test_config_path_and_redis_url_from_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pytest.TempPathFactory
) -> None:
    config = tmp_path / "custom.yaml"  # type: ignore[operator]
    config.write_text("allow_list:\n  - only.example.com\nmax_retries: 1\n", encoding="utf-8")
    monkeypatch.setenv("TOOLS_CONFIG_PATH", str(config))
    monkeypatch.setenv("REDIS_URL", "redis://example:6379/0")
    settings = load_settings()
    assert settings.allow_list == ["only.example.com"]
    assert settings.max_retries == 1
    assert settings.redis_url == "redis://example:6379/0"
