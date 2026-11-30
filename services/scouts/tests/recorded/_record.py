"""Re-record the M5 responses used by test_behaviour.py from the real M5 connectors and fixtures.
Run from services/tools:  python ../scouts/tests/recorded/_record.py"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from app.connectors.base import Cleaner
from app.connectors.hackernews import HackerNewsConnector
from app.errors import FetchError
from app.models import SearchResponse

from tests.conftest import json_response, make_fetcher

OUT = Path(__file__).parent


async def search(fixture: str, query: str) -> SearchResponse:
    fetcher, _, _ = make_fetcher(lambda r: json_response(fixture))
    clean = Cleaner()
    cards = await HackerNewsConnector().search(fetcher, query, 10, clean)
    return SearchResponse(
        source="hackernews", query=query, status="ok" if cards else "empty",
        count=len(cards), cards=cards, removed=clean.removed,
        injection_suspected=clean.suspected,
    )


async def main() -> None:
    pairs = (("m5_poisoned.json", "hn_algolia.json"), ("m5_empty.json", "hn_empty.json"))
    for name, fixture in pairs:
        resp = await search(fixture, "x")
        (OUT / name).write_text(resp.model_dump_json(indent=1), encoding="utf-8")
    err = FetchError("timeout", "The request to hn.algolia.com timed out.", 504)
    (OUT / "m5_timeout.json").write_text(json.dumps(err.to_body(), indent=1), encoding="utf-8")

asyncio.run(main())
