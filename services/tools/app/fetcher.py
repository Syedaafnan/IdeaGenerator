"""The controlled fetcher: allow-list, robots.txt, rate limit, cache, retries, size limit."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.cache import Cache
from app.config import Settings
from app.errors import FetchError
from app.ratelimit import TokenBucket

logger = logging.getLogger("tools.fetcher")

RETRY_STATUSES = {429, 500, 502, 503, 504}
REDIRECT_STATUSES = {301, 302, 303, 307, 308}

Sleep = Callable[[float], Awaitable[None]]
Clock = Callable[[], float]


@dataclass
class RawResponse:
    """Untrusted raw response. Only the sanitiser and the connectors may read it."""

    url: str
    status: int
    content_type: str
    text: str
    from_cache: bool = False


@dataclass
class _Raw:
    status: int
    headers: dict[str, str]
    body: bytes


class Fetcher:
    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient,
        cache: Cache,
        *,
        sleep: Sleep = asyncio.sleep,
        clock: Clock = time.monotonic,
    ) -> None:
        self.settings = settings
        self.client = client
        self.cache = cache
        self.sleep = sleep
        self.clock = clock
        self._allow = [h.lower() for h in settings.allow_list]
        self._robots_exempt = {h.lower() for h in settings.robots_exempt}
        self._buckets: dict[str, TokenBucket] = {}

    # allow-list

    def check_allowed(self, url: str) -> str:
        """Return the host if the URL may be fetched, else raise a 403 error."""
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").lower()
            port = parts.port
        except ValueError:
            raise FetchError("invalid_url", "The URL could not be parsed.", 400) from None
        if parts.scheme != "https":
            raise FetchError("scheme_not_allowed", "Only https URLs are allowed.", 403)
        if parts.username or parts.password:
            raise FetchError("invalid_url", "Credentials in URLs are not allowed.", 400)
        if port not in (None, 443):
            raise FetchError("port_not_allowed", "Only the default https port is allowed.", 403)
        if not host or not any(self._host_matches(host, rule) for rule in self._allow):
            raise FetchError(
                "domain_not_allowed", f"Domain '{host}' is not on the allow-list.", 403, domain=host
            )
        return host

    @staticmethod
    def _host_matches(host: str, rule: str) -> bool:
        if rule.startswith("*."):
            return host.endswith(rule[1:]) and host != rule[2:]
        return host == rule

    # public entry point

    async def request(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str | int] | None = None,
        json_body: Any = None,
    ) -> RawResponse:
        if params:
            url = str(httpx.URL(url).copy_merge_params(dict(params)))
        self.check_allowed(url)
        body = json.dumps(json_body, sort_keys=True).encode() if json_body is not None else None
        key = "resp:" + hashlib.sha256(f"{method} {url} {body!r}".encode()).hexdigest()

        cached = await self.cache.get(key)
        if cached:
            try:
                return RawResponse(**json.loads(cached), from_cache=True)
            except (ValueError, TypeError):
                logger.warning("ignoring corrupt cache entry")

        send_headers = {"Accept": "*/*", **(headers or {}), "User-Agent": self.settings.user_agent}
        if body is not None:
            send_headers.setdefault("Content-Type", "application/json")

        current, current_method, current_body = url, method, body
        for _ in range(self.settings.max_redirects + 1):
            host = self.check_allowed(current)  # again on every redirect hop
            await self._check_robots(host, current)
            raw = await self._send(current_method, current, send_headers, current_body)
            location = raw.headers.get("location")
            if raw.status in REDIRECT_STATUSES and location:
                current = urljoin(current, location)
                if raw.status == 303:
                    current_method, current_body = "GET", None
                continue
            break
        else:
            raise FetchError("too_many_redirects", "Too many redirects.", 502)

        if not 200 <= raw.status < 300:
            raise FetchError(
                "upstream_error",
                f"The source answered with HTTP {raw.status}.",
                502,
                upstream_status=raw.status,
            )
        result = RawResponse(
            url=current,
            status=raw.status,
            content_type=raw.headers.get("content-type", ""),
            text=raw.body.decode("utf-8", errors="replace"),
        )
        await self.cache.set(
            key,
            json.dumps(
                {
                    "url": result.url,
                    "status": result.status,
                    "content_type": result.content_type,
                    "text": result.text,
                }
            ),
            self.settings.cache_ttl_seconds,
        )
        return result

    # robots.txt

    async def _check_robots(self, host: str, url: str) -> None:
        if host in self._robots_exempt:
            return
        key = f"robots:{host}"
        stored = await self.cache.get(key)
        if stored is None:
            stored = await self._load_robots(host)
            if stored is not None:
                await self.cache.set(key, stored, self.settings.robots_ttl_seconds)
        # robots.txt unreachable (None): be conservative and refuse, without caching that.
        if stored is None or not self._robots_allows(stored, url):
            raise FetchError(
                "robots_disallowed", f"robots.txt for {host} does not allow this URL.", 403
            )

    async def _load_robots(self, host: str) -> str | None:
        """Return stored robots data as 'ALLOW', 'DISALLOW' or 'RULES\\n<text>', None on failure."""
        try:
            raw = await self._send(
                "GET",
                f"https://{host}/robots.txt",
                {"Accept": "text/plain", "User-Agent": self.settings.user_agent},
                None,
            )
        except FetchError as exc:
            if exc.code == "rate_limited":
                raise
            return None
        if 200 <= raw.status < 300:
            return "RULES\n" + raw.body.decode("utf-8", errors="replace")
        if 400 <= raw.status < 500:
            return "ALLOW"  # RFC 9309: no robots.txt means no restrictions
        return None

    def _robots_allows(self, stored: str, url: str) -> bool:
        if stored == "ALLOW":
            return True
        parser = RobotFileParser()
        parser.parse(stored.removeprefix("RULES\n").splitlines())
        parser.modified()
        return parser.can_fetch(self.settings.robots_agent, url)

    # network

    def _bucket(self, host: str) -> TokenBucket:
        bucket = self._buckets.get(host)
        if bucket is None:
            limit = self.settings.rate_limit_for(host)
            bucket = TokenBucket(limit.rate_per_second, limit.burst, self.clock())
            self._buckets[host] = bucket
        return bucket

    async def _acquire(self, host: str) -> None:
        bucket = self._bucket(host)
        wait = bucket.try_reserve(self.clock(), self.settings.max_wait_seconds)
        if wait is None:
            retry_after = max(1, round(bucket.retry_after() + 0.5))
            raise FetchError(
                "rate_limited",
                f"Rate limit for {host} reached.",
                429,
                headers={"Retry-After": str(retry_after)},
                domain=host,
            )
        if wait > 0:
            await self.sleep(wait)

    def _backoff(self, attempt: int, retry_after: str | None = None) -> float:
        delay = self.settings.backoff_base_seconds * (2.0**attempt)
        if retry_after:
            with contextlib.suppress(ValueError):
                delay = max(delay, float(retry_after))
        return min(delay, self.settings.backoff_max_seconds)

    async def _send(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> _Raw:
        """One logical request: rate limited, with timeout, retries and backoff."""
        host = (urlsplit(url).hostname or "").lower()
        retries = self.settings.max_retries
        failure = "timeout"
        for attempt in range(retries + 1):
            await self._acquire(host)
            try:
                raw = await self._once(method, url, headers, body)
            except httpx.TimeoutException:
                failure = "timeout"
            except httpx.TransportError:
                failure = "network_error"
            else:
                if raw.status not in RETRY_STATUSES or attempt == retries:
                    return raw
                await self.sleep(self._backoff(attempt, raw.headers.get("retry-after")))
                continue
            if attempt < retries:
                await self.sleep(self._backoff(attempt))
        if failure == "timeout":
            raise FetchError("timeout", f"The request to {host} timed out.", 504)
        raise FetchError("network_error", f"Could not reach {host}.", 502)

    async def _once(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> _Raw:
        limit = self.settings.max_response_bytes
        async with self.client.stream(
            method, url, headers=headers, content=body, timeout=self.settings.timeout_seconds
        ) as response:
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > limit:
                raise self._too_large(limit)
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > limit:
                    raise self._too_large(limit)
                chunks.append(chunk)
            return _Raw(
                status=response.status_code,
                headers={k.lower(): v for k, v in response.headers.items()},
                body=b"".join(chunks),
            )

    @staticmethod
    def _too_large(limit: int) -> FetchError:
        return FetchError(
            "response_too_large", f"The response is larger than {limit} bytes.", 413, limit=limit
        )
