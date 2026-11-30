"""Reddit official JSON API. With REDDIT_TOKEN it uses oauth.reddit.com, else the public JSON.

The public host www.reddit.com is subject to robots.txt, which today disallows automated
access, so without a token a search is usually refused by the robots check. That is intended.
"""

from __future__ import annotations

import os

from idea_schemas import Card

from app.connectors.base import (
    Cleaner,
    Connector,
    as_text,
    make_card,
    parse_json,
    parse_time,
)
from app.fetcher import Fetcher

PUBLIC = "https://www.reddit.com/search.json"
OAUTH = "https://oauth.reddit.com/search"


class RedditConnector(Connector):
    name = "reddit"
    platform = "reddit"
    domains = ("www.reddit.com", "oauth.reddit.com")

    async def search(self, fetcher: Fetcher, query: str, limit: int, clean: Cleaner) -> list[Card]:
        query = query.strip()
        if not query:
            return []
        token = os.environ.get("REDDIT_TOKEN")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        raw = await fetcher.request(
            OAUTH if token else PUBLIC,
            headers=headers,
            params={"q": query, "limit": limit, "sort": "relevance", "raw_json": 1, "type": "link"},
        )
        children = (parse_json(raw).get("data") or {}).get("children") or []
        cards: list[Card] = []
        for child in children if isinstance(children, list) else []:
            data = child.get("data") if isinstance(child, dict) else None
            if not isinstance(data, dict) or not data.get("id"):
                continue
            title = clean(as_text(data.get("title")))
            if not title:
                continue
            body = clean(as_text(data.get("selftext")))[:2000]
            permalink = as_text(data.get("permalink"))
            url = (
                f"https://www.reddit.com{permalink}"
                if permalink.startswith("/")
                else ("https://www.reddit.com")
            )
            subreddit = clean(as_text(data.get("subreddit"))) or None
            cards.append(
                make_card(
                    source=self.name,
                    platform=self.platform,
                    native_id=data["id"],
                    url=url,
                    title=title,
                    text=f"{title}\n{body}".strip(),
                    niche=subreddit,
                    published_at=parse_time(data.get("created_utc")),
                )
            )
        return cards[:limit]
