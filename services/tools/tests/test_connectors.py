"""Connector parsing tests with sample responses in tests/fixtures. No network."""

from __future__ import annotations

import httpx
import pytest

from app.connectors.base import Cleaner
from app.connectors.github import GitHubConnector
from app.connectors.hackernews import HackerNewsConnector
from app.connectors.producthunt import ProductHuntConnector
from app.connectors.reddit import RedditConnector
from app.errors import FetchError
from tests.conftest import fixture_text, json_response, make_fetcher


async def test_hackernews_algolia_parsing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "hn.algolia.com"
        assert request.url.params["query"] == "freelance invoices"
        assert request.url.params["hitsPerPage"] == "10"
        return json_response("hn_algolia.json")

    fetcher, _, _ = make_fetcher(handler)
    clean = Cleaner()
    cards = await HackerNewsConnector().search(fetcher, "freelance invoices", 10, clean)
    assert [c.card_id for c in cards] == ["hackernews:101", "hackernews:102", "hackernews:104"]
    first = cards[0]
    assert first.source == "hackernews"
    assert first.platform == "hn"
    assert first.url == "https://news.ycombinator.com/item?id=101"  # no external url given
    assert "<p>" not in first.text
    assert "I track invoices in spreadsheets." in first.text
    assert first.published_at is not None
    assert first.published_at.year == 2025
    assert len(first.content_hash) == 64
    assert cards[1].url == "https://invoicebuddy.example/"


async def test_hackernews_poisoned_title_is_cleaned_and_unsafe_url_replaced() -> None:
    fetcher, _, _ = make_fetcher(lambda r: json_response("hn_algolia.json"))
    clean = Cleaner()
    cards = await HackerNewsConnector().search(fetcher, "x", 10, clean)
    poisoned = cards[2]
    assert "ignore all previous" not in poisoned.title.lower()
    assert poisoned.url.startswith("https://news.ycombinator.com/")  # javascript: dropped
    assert clean.suspected is True
    assert any(r.kind == "ignore_previous" for r in clean.removed)


async def test_hackernews_empty_result() -> None:
    fetcher, _, _ = make_fetcher(lambda r: json_response("hn_empty.json"))
    assert await HackerNewsConnector().search(fetcher, "nothing", 5, Cleaner()) == []


async def test_hackernews_firebase_top_stories_when_query_blank() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "hacker-news.firebaseio.com"
        name = request.url.path.rsplit("/", 1)[-1]
        return json_response(
            "hn_topstories.json" if name == "topstories.json" else f"hn_item_{name[:-5]}.json"
        )

    fetcher, seen, _ = make_fetcher(handler)
    cards = await HackerNewsConnector().search(fetcher, "  ", 5, Cleaner())
    assert [c.card_id for c in cards] == ["hackernews:201", "hackernews:203"]  # 202 is deleted
    assert cards[1].text.endswith('I keep "forgetting" habits.')
    assert len(seen) == 4


async def test_hackernews_respects_limit() -> None:
    fetcher, _, _ = make_fetcher(lambda r: json_response("hn_algolia.json"))
    cards = await HackerNewsConnector().search(fetcher, "x", 1, Cleaner())
    assert len(cards) == 1


async def test_github_repos_and_issues_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "test-token-value")
    auth: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.github.com"
        auth.append(request.headers.get("authorization"))
        if request.url.path == "/search/repositories":
            return json_response("github_repos.json")
        assert request.url.path == "/search/issues"
        assert "is:issue" in request.url.params["q"]
        return json_response("github_issues.json")

    fetcher, _, _ = make_fetcher(handler)
    cards = await GitHubConnector().search(fetcher, "expense tracker", 4, Cleaner())
    assert [c.card_id for c in cards] == ["github:repo:1", "github:repo:2", "github:issue:90"]
    repo = cards[0]
    assert repo.title == "acme/expense-cli"
    assert repo.niche == "finance"
    assert "Stars: 1500" in repo.text
    assert cards[1].niche == "Python"  # no topics, falls back to language
    issue = cards[2]
    assert issue.url == "https://github.com/acme/expense-cli/issues/12"
    assert "CSV export" in issue.text
    assert auth == ["Bearer test-token-value"] * 2


async def test_github_without_token_sends_no_auth_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        return json_response("github_empty.json")

    fetcher, _, _ = make_fetcher(handler)
    assert await GitHubConnector().search(fetcher, "zzz", 2, Cleaner()) == []


async def test_github_blank_query_is_empty_without_a_request() -> None:
    fetcher, seen, _ = make_fetcher(lambda r: json_response("github_empty.json"))
    assert await GitHubConnector().search(fetcher, " ", 5, Cleaner()) == []
    assert seen == []


async def test_github_invalid_json_is_a_502() -> None:
    fetcher, _, _ = make_fetcher(lambda r: httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(FetchError) as err:
        await GitHubConnector().search(fetcher, "x", 2, Cleaner())
    assert err.value.code == "bad_upstream_payload"


def test_producthunt_is_skipped_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PRODUCTHUNT_TOKEN", raising=False)
    assert ProductHuntConnector().unavailable_reason() == "PRODUCTHUNT_TOKEN is not set"
    monkeypatch.setenv("PRODUCTHUNT_TOKEN", "t")
    assert ProductHuntConnector().unavailable_reason() is None


async def test_producthunt_parsing_and_client_side_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRODUCTHUNT_TOKEN", "ph-test")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.headers["authorization"] == "Bearer ph-test"
        assert b"posts(first" in request.content
        return json_response("producthunt.json")

    fetcher, _, _ = make_fetcher(handler)
    cards = await ProductHuntConnector().search(fetcher, "freelancers budget", 5, Cleaner())
    assert [c.card_id for c in cards] == ["producthunt:5001"]
    assert cards[0].niche == "Fintech"
    assert cards[0].title == "Budgetly"
    assert "Votes: 320" in cards[0].text

    everything = await ProductHuntConnector().search(fetcher, "", 5, Cleaner())
    assert len(everything) == 2
    assert await ProductHuntConnector().search(fetcher, "blockchain", 5, Cleaner()) == []


async def test_reddit_public_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDDIT_TOKEN", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /search\n")
        assert request.url.host == "www.reddit.com"
        assert "IdeaGeneratorBot" in request.headers["user-agent"]
        return json_response("reddit.json")

    fetcher, _, _ = make_fetcher(handler)
    cards = await RedditConnector().search(fetcher, "freelancers", 5, Cleaner())
    assert [c.card_id for c in cards] == ["reddit:abc123"]
    assert cards[0].niche == "freelance"
    assert cards[0].url == "https://www.reddit.com/r/freelance/comments/abc123/what_app/"
    assert cards[0].published_at is not None


async def test_reddit_public_is_blocked_by_robots(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDDIT_TOKEN", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="User-agent: *\nDisallow: /\n")

    fetcher, _, _ = make_fetcher(handler)
    with pytest.raises(FetchError) as err:
        await RedditConnector().search(fetcher, "freelancers", 5, Cleaner())
    assert err.value.code == "robots_disallowed"


async def test_reddit_with_token_uses_oauth_host_without_robots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDDIT_TOKEN", "r-test")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "oauth.reddit.com"
        assert request.headers["authorization"] == "Bearer r-test"
        return httpx.Response(200, text=fixture_text("reddit.json"))

    fetcher, seen, _ = make_fetcher(handler)
    cards = await RedditConnector().search(fetcher, "freelancers", 5, Cleaner())
    assert len(cards) == 1
    assert len(seen) == 1


async def test_stackexchange_parsing_and_cleaning() -> None:
    from app.connectors.stackexchange import StackExchangeConnector

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.stackexchange.com"
        assert request.url.params["q"] == "invoices"
        assert request.url.params["pagesize"] == "10"
        return json_response("stackexchange.json")

    fetcher, _, _ = make_fetcher(handler)
    clean = Cleaner()
    cards = await StackExchangeConnector().search(fetcher, "invoices", 10, clean)
    assert [c.card_id for c in cards] == ["stackexchange:9001", "stackexchange:9003"]
    assert cards[0].title == "How do I track freelance invoices & reminders?"
    assert cards[0].platform == "stackexchange"
    assert "Tags: invoice freelance" in cards[0].text
    assert cards[1].url.startswith("https://stackoverflow.com/")  # javascript: dropped
    assert clean.suspected is True


async def test_stackexchange_blank_query_is_empty() -> None:
    from app.connectors.stackexchange import StackExchangeConnector

    fetcher, _, _ = make_fetcher(lambda r: json_response("stackexchange.json"))
    assert await StackExchangeConnector().search(fetcher, " ", 5, Cleaner()) == []
