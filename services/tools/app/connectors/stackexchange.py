"""Stack Exchange (Stack Overflow) search through the official API. No key needed."""

from __future__ import annotations

import html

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

SEARCH = "https://api.stackexchange.com/2.3/search/advanced"
SITE = "stackoverflow"


class StackExchangeConnector(Connector):
    name = "stackexchange"
    platform = "stackexchange"
    domains = ("api.stackexchange.com",)

    async def search(self, fetcher: Fetcher, query: str, limit: int, clean: Cleaner) -> list[Card]:
        query = query.strip()
        if not query:
            return []
        raw = await fetcher.request(
            SEARCH,
            params={
                "q": query,
                "site": SITE,
                "order": "desc",
                "sort": "votes",
                "pagesize": limit,
                "filter": "withbody",
            },
        )
        items = parse_json(raw).get("items", [])
        cards: list[Card] = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not item.get("question_id"):
                continue
            title = clean(html.unescape(as_text(item.get("title"))))
            if not title:
                continue
            body = clean(as_text(item.get("body")))
            tags = item.get("tags")
            tag_text = (
                " ".join(t for t in tags if isinstance(t, str)) if isinstance(tags, list) else ""
            )
            fallback = f"https://stackoverflow.com/questions/{item['question_id']}"
            cards.append(
                make_card(
                    source=self.name,
                    platform=self.platform,
                    native_id=item["question_id"],
                    url=safe_url(item.get("link"), fallback),
                    title=title,
                    text=f"{title}\n{body}\nTags: {tag_text}".strip(),
                    published_at=parse_time(item.get("creation_date")),
                )
            )
        return cards[:limit]
