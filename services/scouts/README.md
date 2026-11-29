# M4 Scouts and M6i Ingestion

Collects idea cards from at least three sources and keeps a snapshot. The scouts never touch the internet themselves: every search goes through the Tool Layer (M5), which owns the allow-list, rate limits, robots.txt and the sanitiser.

## Sources

| Source | Platform | Key needed |
|---|---|---|
| hackernews | hn | no |
| github | github | optional `GITHUB_TOKEN` on the Tool Layer (higher limits) |
| stackexchange | stackexchange | no |

Product Hunt and Reddit exist in the Tool Layer and can be added to `config/scouts-config.yaml` once tokens are set.

## What a run does

1. Reads the plan in `config/scouts-config.yaml` (50 topics per source).
2. Runs the sources in parallel. Inside a source, queries run one after another with a pause.
3. Retries on 429 and 5xx with backoff, honouring `Retry-After`. A failing query is recorded and skipped, it never stops the source.
4. Drops cards with almost no text and trims long text (`max_text_chars`).
5. Removes duplicates by card id, content hash, and platform plus normalised title. Re-running adds only new cards.
6. Appends new cards to the snapshot file (one JSON line per card).

## Commands

```
python -m scouts.cli run --snapshot snapshots/cards.jsonl            # all sources
python -m scouts.cli run --source hackernews --snapshot snapshots/cards.jsonl
uvicorn scouts.main:create_app --factory                             # on demand API
```

Environment: `TOOLS_URL` (default from the config file), `SCOUTS_CONFIG_PATH`, `SNAPSHOT_PATH` (API mode).

API: `POST /run {"sources": [...]}`, `GET /status`, `GET /sources`, `GET /health`, `GET /ready`.

## Tests

```
pip install -r requirements.txt
pytest
```

Tests use a mock Tool Layer and make no network calls.
