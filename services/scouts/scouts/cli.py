"""Command line entry, used by the CronJob and for manual runs.

Example: python -m scouts.cli run --snapshot snapshots/cards.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import sys

import httpx

from scouts.client import ToolClient
from scouts.config import load_config
from scouts.runner import run_all
from scouts.store import SnapshotStore


async def _run(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    async with httpx.AsyncClient() as http:
        client = ToolClient(
            http, cfg.tools_url, max_retries=cfg.max_retries, backoff_seconds=cfg.backoff_seconds
        )
        report = await run_all(cfg, client, SnapshotStore(args.snapshot), args.source or None)
    for src in report.sources:
        line = (
            f"{src.source}: queries={src.queries_run} fetched={src.fetched} added={src.added} "
            f"duplicates={src.duplicates} short={src.too_short} failures={len(src.failures)}"
        )
        if src.skipped_reason:
            line += f" skipped={src.skipped_reason}"
        print(line)
    print(f"added {report.total_added}, snapshot now holds {report.total_in_snapshot} cards")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scouts")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="collect cards from the configured sources")
    run.add_argument("--snapshot", default="snapshots/cards.jsonl")
    run.add_argument("--config", default=None)
    run.add_argument("--source", action="append", help="limit to one source (repeatable)")
    args = parser.parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":
    sys.exit(main())
