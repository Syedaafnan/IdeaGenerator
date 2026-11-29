"""Client for the Tool Layer. The scouts never open a connection to the internet themselves."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from idea_schemas import Card


class ToolError(Exception):
    """The Tool Layer could not serve this search after all retries."""


class SearchOutcome:
    def __init__(self, status: str, cards: list[Card], reason: str | None = None) -> None:
        self.status = status
        self.cards = cards
        self.reason = reason


class ToolClient:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        *,
        max_retries: int = 3,
        backoff_seconds: float = 2.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._base = base_url.rstrip("/")
        self._max_retries = max_retries
        self._backoff = backoff_seconds
        self._sleep = sleep

    async def search(self, source: str, query: str, limit: int) -> SearchOutcome:
        body = {"source": source, "query": query, "limit": limit}
        last = "no attempt made"
        for attempt in range(self._max_retries + 1):
            try:
                resp = await self._client.post(f"{self._base}/search", json=body, timeout=60.0)
            except httpx.HTTPError as exc:
                last = f"network error: {type(exc).__name__}"
                await self._sleep(self._backoff * (2**attempt))
                continue
            if resp.status_code == 200:
                return self._parse(resp.json())
            last = f"HTTP {resp.status_code}"
            if resp.status_code == 429 or resp.status_code >= 500:
                wait = self._retry_after(resp) or self._backoff * (2**attempt)
                await self._sleep(wait)
                continue
            break  # other 4xx errors will not improve on retry
        raise ToolError(f"{source} '{query}': {last}")

    @staticmethod
    def _retry_after(resp: httpx.Response) -> float | None:
        try:
            return float(resp.headers.get("Retry-After", ""))
        except ValueError:
            return None

    @staticmethod
    def _parse(data: dict[str, Any]) -> SearchOutcome:
        cards = [Card.model_validate(c) for c in data.get("cards", [])]
        return SearchOutcome(str(data.get("status", "ok")), cards, data.get("reason"))
