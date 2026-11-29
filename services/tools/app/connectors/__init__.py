"""Source connectors. Each returns Card objects with sanitised text."""

from __future__ import annotations

from app.connectors.base import Connector
from app.connectors.github import GitHubConnector
from app.connectors.hackernews import HackerNewsConnector
from app.connectors.producthunt import ProductHuntConnector
from app.connectors.reddit import RedditConnector
from app.connectors.stackexchange import StackExchangeConnector


def build_registry() -> dict[str, Connector]:
    connectors: list[Connector] = [
        HackerNewsConnector(),
        GitHubConnector(),
        ProductHuntConnector(),
        RedditConnector(),
        StackExchangeConnector(),
    ]
    return {c.name: c for c in connectors}
