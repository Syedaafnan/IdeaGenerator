"""Hacker News: Algolia search for queries, Firebase API for top stories."""

from __future__ import annotations

from typing import Any

from idea_schemas import Card

from app.connectors.base import (
    Cleaner,
    Connector,
    as_text,
    make_card,
    parse_json,
    parse_time,
    safe_url,
)
from app.fetcher import Fetcher

ALGOLIA = "https://hn.algolia.com/api/v1/search"
FIREBASE = "https://hacker-news.firebaseio.com/v0"
MAX_TOP = 30


class HackerNewsConnector(Connector):
    name = "hackernews"
    platform = "hn"
    domains = ("hn.algolia.com", "hacker-news.firebaseio.com")

    async def search(self, fetcher: Fetcher, query: str, limit: int, clean: Cleaner) -> list[Card]:
        if query.strip():
            return await self._algolia(fetcher, query.strip(), limit, clean)
        return await self._top_stories(fetcher, min(limit, MAX_TOP), clean)

    async def _algolia(
        self, fetcher: Fetcher, query: str, limit: int, clean: Cleaner
    ) -> list[Card]:
        raw = await fetcher.request(
            ALGOLIA, params={"query": query, "tags": "story", "hitsPerPage": limit}
        )
        hits = parse_json(raw).get("hits", [])
        cards: list[Card] = []
        for hit in hits if isinstance(hits, list) else []:
            if not isinstance(hit, dict):
                continue
            item_id = hit.get("objectID")
            title = clean(as_text(hit.get("title")) or as_text(hit.get("story_title")))
            if not item_id or not title:
                continue
            body = as_text(hit.get("story_text"))
            cards.append(self._card(hit, str(item_id), title, body, clean))
        return cards[:limit]

    async def _top_stories(self, fetcher: Fetcher, limit: int, clean: Cleaner) -> list[Card]:
        ids = parse_json(await fetcher.request(f"{FIREBASE}/topstories.json"))
        cards: list[Card] = []
        for item_id in ids[: limit * 2] if isinstance(ids, list) else []:
            if len(cards) >= limit:
                break
            item = parse_json(await fetcher.request(f"{FIREBASE}/item/{int(item_id)}.json"))
            if not isinstance(item, dict) or item.get("deleted") or item.get("dead"):
                continue
            title = clean(as_text(item.get("title")))
            if not title:
                continue
            cards.append(self._card(item, str(item_id), title, as_text(item.get("text")), clean))
        return cards

    def _card(
        self, data: dict[str, Any], item_id: str, title: str, body: str, clean: Cleaner
    ) -> Card:
        text = clean(body)
        fallback = f"https://news.ycombinator.com/item?id={item_id}"
        return make_card(
            source=self.name,
            platform=self.platform,
            native_id=item_id,
            url=safe_url(data.get("url"), fallback),
            title=title,
            text=f"{title}\n{text}".strip(),
            published_at=parse_time(data.get("created_at") or data.get("time")),
        )
