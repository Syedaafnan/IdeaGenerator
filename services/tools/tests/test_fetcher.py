"""Fetcher behaviour: allow-list, robots.txt, rate limit, cache, retry, size limit, empty."""

from __future__ import annotations

import httpx
import pytest

from app.cache import RedisCache
from app.config import RateLimit
from app.errors import FetchError
from tests.conftest import FakeTime, Handler, make_fetcher, make_settings

OK_JSON = {"content-type": "application/json"}


def ok_handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text='{"ok": true}', headers=OK_JSON)


async def test_allow_list_blocks_unknown_domain() -> None:
    fetcher, seen, _ = make_fetcher(ok_handler)
    with pytest.raises(FetchError) as err:
        await fetcher.request("https://evil.example.com/data")
    assert err.value.code == "domain_not_allowed"
    assert err.value.status_code == 403
    assert seen == []  # nothing left the process


@pytest.mark.parametrize(
    "url",
    [
        "http://hn.algolia.com/api/v1/search",  # not https
        "https://hn.algolia.com.evil.example/x",  # look-alike host
        "https://user:pw@hn.algolia.com/x",  # credentials
        "https://hn.algolia.com:8443/x",  # odd port
        "https://127.0.0.1/x",  # raw IP
    ],
)
async def test_allow_list_rejects_tricky_urls(url: str) -> None:
    fetcher, seen, _ = make_fetcher(ok_handler)
    with pytest.raises(FetchError):
        await fetcher.request(url)
    assert seen == []


async def test_redirect_to_blocked_domain_is_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://evil.example.com/steal"})

    fetcher, seen, _ = make_fetcher(handler)
    with pytest.raises(FetchError) as err:
        await fetcher.request("https://hn.algolia.com/api/v1/search")
    assert err.value.code == "domain_not_allowed"
    assert [r.url.host for r in seen] == ["hn.algolia.com"]


async def test_redirect_within_allow_list_is_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old":
            return httpx.Response(301, headers={"location": "/new"})
        return httpx.Response(200, text="moved", headers={"content-type": "text/plain"})

    fetcher, _, _ = make_fetcher(handler)
    result = await fetcher.request("https://hn.algolia.com/old")
    assert result.text == "moved"
    assert result.url == "https://hn.algolia.com/new"


async def test_wildcard_rule_matches_subdomains_only() -> None:
    fetcher, _, _ = make_fetcher(ok_handler, make_settings(allow_list=["*.example.org"]))
    assert fetcher.check_allowed("https://a.example.org/x") == "a.example.org"
    with pytest.raises(FetchError):
        fetcher.check_allowed("https://example.org/x")


# robots.txt


def robots_handler(robots_body: str, page_body: str = "hello") -> tuple[Handler, list[str]]:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots_body)
        return httpx.Response(200, text=page_body, headers={"content-type": "text/html"})

    return handler, paths


async def test_robots_disallow_blocks_fetch() -> None:
    handler, paths = robots_handler("User-agent: *\nDisallow: /private\n")
    fetcher, _, _ = make_fetcher(handler)
    with pytest.raises(FetchError) as err:
        await fetcher.request("https://github.com/private/page")
    assert err.value.code == "robots_disallowed"
    assert "/private/page" not in paths  # the page itself was never requested


async def test_robots_disallow_for_our_agent_is_honoured() -> None:
    handler, _ = robots_handler("User-agent: IdeaGeneratorBot\nDisallow: /\n")
    fetcher, _, _ = make_fetcher(handler)
    with pytest.raises(FetchError) as err:
        await fetcher.request("https://github.com/anything")
    assert err.value.code == "robots_disallowed"


async def test_robots_allowed_path_and_robots_is_cached() -> None:
    handler, paths = robots_handler("User-agent: *\nDisallow: /private\n")
    fetcher, _, _ = make_fetcher(handler)
    await fetcher.request("https://github.com/public/one")
    await fetcher.request("https://github.com/public/two")
    assert paths.count("/robots.txt") == 1


async def test_robots_missing_means_allowed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text="page")

    fetcher, _, _ = make_fetcher(handler)
    assert (await fetcher.request("https://github.com/x")).text == "page"


async def test_robots_server_error_blocks_conservatively() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(503)
        return httpx.Response(200, text="page")

    fetcher, seen, _ = make_fetcher(handler, make_settings(max_retries=0))
    with pytest.raises(FetchError) as err:
        await fetcher.request("https://github.com/x")
    assert err.value.code == "robots_disallowed"
    assert all(r.url.path == "/robots.txt" for r in seen)


async def test_documented_api_host_skips_robots() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path != "/robots.txt"
        return httpx.Response(200, text="{}")

    fetcher, _, _ = make_fetcher(handler)
    await fetcher.request("https://api.github.com/search/repositories")


async def test_exempt_list_is_configurable() -> None:
    handler, paths = robots_handler("User-agent: *\nDisallow: /\n")
    settings = make_settings(robots_exempt=["github.com"])
    fetcher, _, _ = make_fetcher(handler, settings)
    await fetcher.request("https://github.com/anything")
    assert "/robots.txt" not in paths


# rate limit


async def test_rate_limit_refuses_when_wait_is_too_long() -> None:
    settings = make_settings(
        domain_rate_limits={"hn.algolia.com": RateLimit(rate_per_second=0.1, burst=2)},
        max_wait_seconds=1.0,
    )
    fetcher, seen, _ = make_fetcher(ok_handler, settings)
    await fetcher.request("https://hn.algolia.com/a")
    await fetcher.request("https://hn.algolia.com/b")
    with pytest.raises(FetchError) as err:
        await fetcher.request("https://hn.algolia.com/c")
    assert err.value.code == "rate_limited"
    assert err.value.status_code == 429
    assert int(err.value.headers["Retry-After"]) >= 1
    assert len(seen) == 2


async def test_rate_limit_waits_when_short_and_is_per_domain() -> None:
    settings = make_settings(
        domain_rate_limits={"hn.algolia.com": RateLimit(rate_per_second=2.0, burst=1)},
        max_wait_seconds=1.0,
    )
    fetcher, _, fake = make_fetcher(ok_handler, settings)
    await fetcher.request("https://hn.algolia.com/a")
    await fetcher.request("https://hn.algolia.com/b")  # must wait 0.5 s for a token
    assert fake.sleeps == [pytest.approx(0.5)]
    await fetcher.request("https://api.github.com/a")  # other domain has its own bucket
    assert fake.sleeps == [pytest.approx(0.5)]


# cache


async def test_cache_hit_avoids_second_request() -> None:
    fetcher, seen, _ = make_fetcher(ok_handler)
    first = await fetcher.request("https://hn.algolia.com/api/v1/search", params={"query": "x"})
    second = await fetcher.request("https://hn.algolia.com/api/v1/search", params={"query": "x"})
    assert len(seen) == 1
    assert first.from_cache is False
    assert second.from_cache is True
    assert second.text == first.text


async def test_cache_expires_after_ttl() -> None:
    fetcher, seen, fake = make_fetcher(ok_handler, make_settings(cache_ttl_seconds=60))
    await fetcher.request("https://hn.algolia.com/a")
    fake.now += 61
    await fetcher.request("https://hn.algolia.com/a")
    assert len(seen) == 2


async def test_errors_are_not_cached() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(404 if calls["n"] == 1 else 200, text="x")

    fetcher, _, _ = make_fetcher(handler)
    with pytest.raises(FetchError):
        await fetcher.request("https://hn.algolia.com/a")
    assert (await fetcher.request("https://hn.algolia.com/a")).text == "x"


class FakeRedis:
    def __init__(self, broken: bool = False) -> None:
        self.data: dict[str, tuple[str, int | None]] = {}
        self.broken = broken

    async def get(self, key: str) -> str | None:
        if self.broken:
            raise ConnectionError("down")
        item = self.data.get(key)
        return item[0] if item else None

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        if self.broken:
            raise ConnectionError("down")
        self.data[key] = (value, ex)

    async def aclose(self) -> None:
        return None


async def test_redis_cache_stores_with_ttl_and_prefix() -> None:
    redis = FakeRedis()
    cache = RedisCache(redis)
    await cache.set("k", "v", 30)
    assert redis.data == {"tools:k": ("v", 30)}
    assert await cache.get("k") == "v"


async def test_redis_cache_degrades_to_memory_when_redis_fails() -> None:
    cache = RedisCache(FakeRedis(broken=True))
    await cache.set("k", "v", 30)
    assert await cache.get("k") == "v"


# timeout, retry, size, empty


async def test_timeout_is_retried_with_backoff_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            raise httpx.ConnectTimeout("slow", request=request)
        return httpx.Response(200, text="finally")

    fetcher, _, fake = make_fetcher(handler)
    result = await fetcher.request("https://hn.algolia.com/a")
    assert result.text == "finally"
    assert calls["n"] == 3
    assert fake.sleeps == [0.5, 1.0]


async def test_timeout_gives_up_after_retries() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    fetcher, seen, _ = make_fetcher(handler)
    with pytest.raises(FetchError) as err:
        await fetcher.request("https://hn.algolia.com/a")
    assert err.value.code == "timeout"
    assert err.value.status_code == 504
    assert len(seen) == 3  # first try plus two retries


async def test_server_error_is_retried_and_429_honours_retry_after() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503)
        if calls["n"] == 2:
            return httpx.Response(429, headers={"retry-after": "3"})
        return httpx.Response(200, text="ok")

    fetcher, _, fake = make_fetcher(handler)
    assert (await fetcher.request("https://hn.algolia.com/a")).text == "ok"
    assert fake.sleeps == [0.5, 3.0]


async def test_client_error_is_not_retried() -> None:
    fetcher, seen, _ = make_fetcher(lambda r: httpx.Response(404))
    with pytest.raises(FetchError) as err:
        await fetcher.request("https://hn.algolia.com/a")
    assert err.value.code == "upstream_error"
    assert err.value.extra["upstream_status"] == 404
    assert len(seen) == 1


async def test_size_limit_on_body() -> None:
    fetcher, _, _ = make_fetcher(
        lambda r: httpx.Response(200, content=b"x" * 5000), make_settings(max_response_bytes=1000)
    )
    with pytest.raises(FetchError) as err:
        await fetcher.request("https://hn.algolia.com/a")
    assert err.value.code == "response_too_large"
    assert err.value.status_code == 413


async def test_size_limit_on_declared_content_length() -> None:
    fetcher, _, _ = make_fetcher(
        lambda r: httpx.Response(200, content=b"ok", headers={"content-length": "99999999"}),
        make_settings(max_response_bytes=1000),
    )
    with pytest.raises(FetchError) as err:
        await fetcher.request("https://hn.algolia.com/a")
    assert err.value.code == "response_too_large"


async def test_empty_source_body() -> None:
    fetcher, _, _ = make_fetcher(lambda r: httpx.Response(200, content=b""))
    result = await fetcher.request("https://hn.algolia.com/a")
    assert result.text == ""
    assert result.status == 200


def test_fake_time_is_deterministic(fake_time: FakeTime) -> None:
    assert fake_time.clock() == 1000.0
