"""GitHub REST search of repositories and issues. GITHUB_TOKEN is optional (higher limits)."""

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
    safe_url,
)
from app.fetcher import Fetcher

BASE = "https://api.github.com"


class GitHubConnector(Connector):
    name = "github"
    platform = "github"
    domains = ("api.github.com",)

    @staticmethod
    def _headers() -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def search(self, fetcher: Fetcher, query: str, limit: int, clean: Cleaner) -> list[Card]:
        query = query.strip()
        if not query:
            return []  # GitHub search needs a query
        repo_limit = (limit + 1) // 2
        issue_limit = limit - repo_limit
        cards = await self._repos(fetcher, query, repo_limit, clean)
        if issue_limit:
            cards += await self._issues(fetcher, query, issue_limit, clean)
        return cards[:limit]

    async def _repos(self, fetcher: Fetcher, query: str, limit: int, clean: Cleaner) -> list[Card]:
        raw = await fetcher.request(
            f"{BASE}/search/repositories",
            headers=self._headers(),
            params={"q": query, "sort": "stars", "order": "desc", "per_page": limit},
        )
        items = parse_json(raw).get("items", [])
        cards: list[Card] = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not item.get("id") or not item.get("full_name"):
                continue
            title = clean(as_text(item.get("full_name")))
            description = clean(as_text(item.get("description")))
            topics = [clean(t) for t in item.get("topics") or [] if isinstance(t, str)]
            niche = topics[0] if topics else (clean(as_text(item.get("language"))) or None)
            stars = item.get("stargazers_count")
            text = f"{title}\n{description}".strip()
            if topics:
                text += f"\nTopics: {', '.join(topics)}"
            if isinstance(stars, int):
                text += f"\nStars: {stars}"
            cards.append(
                make_card(
                    source=self.name,
                    platform=self.platform,
                    native_id=f"repo:{item['id']}",
                    url=safe_url(item.get("html_url"), f"https://github.com/{title}"),
                    title=title,
                    text=text,
                    niche=niche,
                    published_at=parse_time(item.get("created_at")),
                )
            )
        return cards

    async def _issues(self, fetcher: Fetcher, query: str, limit: int, clean: Cleaner) -> list[Card]:
        raw = await fetcher.request(
            f"{BASE}/search/issues",
            headers=self._headers(),
            params={"q": f"{query} is:issue", "sort": "reactions", "per_page": limit},
        )
        items = parse_json(raw).get("items", [])
        cards: list[Card] = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            title = clean(as_text(item.get("title")))
            if not title:
                continue
            body = clean(as_text(item.get("body")))[:2000]
            fallback = "https://github.com"
            cards.append(
                make_card(
                    source=self.name,
                    platform=self.platform,
                    native_id=f"issue:{item['id']}",
                    url=safe_url(item.get("html_url"), fallback),
                    title=title,
                    text=f"{title}\n{body}".strip(),
                    published_at=parse_time(item.get("created_at")),
                )
            )
        return cards
