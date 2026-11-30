"""Product Hunt GraphQL API. Needs PRODUCTHUNT_TOKEN, skipped cleanly when it is missing."""

from __future__ import annotations

import os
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

ENDPOINT = "https://api.producthunt.com/v2/api/graphql"
GRAPHQL = """
query Posts($first: Int!) {
  posts(first: $first, order: VOTES) {
    edges { node {
      id name tagline description url votesCount createdAt
      topics(first: 3) { edges { node { name } } }
    } }
  }
}
"""
FETCH_WINDOW = 50


class ProductHuntConnector(Connector):
    name = "producthunt"
    platform = "producthunt"
    domains = ("api.producthunt.com",)

    def unavailable_reason(self) -> str | None:
        if not os.environ.get("PRODUCTHUNT_TOKEN"):
            return "PRODUCTHUNT_TOKEN is not set"
        return None

    async def search(self, fetcher: Fetcher, query: str, limit: int, clean: Cleaner) -> list[Card]:
        token = os.environ.get("PRODUCTHUNT_TOKEN", "")
        raw = await fetcher.request(
            ENDPOINT,
            method="POST",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            json_body={"query": GRAPHQL, "variables": {"first": FETCH_WINDOW}},
        )
        payload = parse_json(raw)
        edges = ((payload.get("data") or {}).get("posts") or {}).get("edges") or []
        terms = [t for t in query.lower().split() if t]
        cards: list[Card] = []
        for edge in edges if isinstance(edges, list) else []:
            node = edge.get("node") if isinstance(edge, dict) else None
            if not isinstance(node, dict) or not node.get("id"):
                continue
            title = clean(as_text(node.get("name")))
            tagline = clean(as_text(node.get("tagline")))
            description = clean(as_text(node.get("description")))
            haystack = f"{title} {tagline} {description}".lower()
            if terms and not all(t in haystack for t in terms):
                continue  # the API has no free text search, so filter here
            cards.append(self._card(node, title, tagline, description, clean))
            if len(cards) >= limit:
                break
        return cards

    def _card(
        self, node: dict[str, Any], title: str, tagline: str, description: str, clean: Cleaner
    ) -> Card:
        topic_edges = (node.get("topics") or {}).get("edges") or []
        topics = [
            clean(as_text(e["node"].get("name")))
            for e in topic_edges
            if isinstance(e, dict) and isinstance(e.get("node"), dict)
        ]
        text = f"{title}: {tagline}\n{description}".strip()
        votes = node.get("votesCount")
        if isinstance(votes, int):
            text += f"\nVotes: {votes}"
        return make_card(
            source=self.name,
            platform=self.platform,
            native_id=node["id"],
            url=safe_url(node.get("url"), "https://www.producthunt.com"),
            title=title,
            text=text,
            niche=topics[0] if topics else None,
            published_at=parse_time(node.get("createdAt")),
        )
