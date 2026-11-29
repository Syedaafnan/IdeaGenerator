# M5 Tool Layer

The single controlled exit to the internet. Every other module reaches outside sources only through this service.
Fetched text is data, never instructions: it is sanitised and wrapped in an untrusted envelope before anyone sees it.

## Endpoints

| Method and path | Purpose |
|---|---|
| `GET /health` | Liveness. Always `{"status": "ok"}` while the process runs. |
| `GET /ready` | Readiness. 200 with the cache backend (`redis` or `memory`), 503 while starting. |
| `POST /fetch` | Body `{"url": "...", "source": "optional name"}`. Returns the sanitised, enveloped page. |
| `GET /sources` | Connectors and whether each is available (for example a missing token). |
| `POST /llm/chat` | Hosted model proxy for other modules (see below). |
| `POST /search` | Body `{"source": "hackernews", "query": "...", "limit": 10}`. Returns `Card` objects. |

Errors are JSON `{"error": {"code", "message", ...}}`. Codes: `domain_not_allowed` (403), `scheme_not_allowed` (403),
`robots_disallowed` (403), `rate_limited` (429 with `Retry-After`), `response_too_large` (413), `timeout` (504),
`network_error` (502), `upstream_error` (502, with `upstream_status`), `bad_upstream_payload` (502), `unknown_source` (404).

`/search` returns `status` `ok`, `empty` (the source had nothing) or `skipped` (for example `PRODUCTHUNT_TOKEN` is not set).
It also returns `injection_suspected` and the list of removals made while cleaning the cards.

## Hosted model proxy (`POST /llm/chat`)

Only the Tool Layer reaches the internet, so a module that needs a hosted model (the scorer fallback) calls this endpoint instead of calling Gemini. The proxy talks to one fixed host (`generativelanguage.googleapis.com`), never to a URL from the caller.

Request: `{"messages": [{"role": "system|user|assistant", "content": "..."}], "temperature": 0.0, "json": true}`.
Reply 200: `{"text": "<raw model text>", "model": "<name>", "cost_usd": <float>, "tokens_in": <int>, "tokens_out": <int>}`.
Errors carry `{"detail": "...", "error": {...}}`: 502 the hosted model could not answer (no keys, every key failed or resting, refused request, unusable reply), 413 too many characters or messages, 429 more than the per minute limit (with `Retry-After`), 422 a bad body.

| Setting (environment) | Meaning | Default |
|---|---|---|
| `KEY1`, `KEY2`, `KEY3` | API keys, tried in turn. From the secret `idea-secrets`, all optional | none |
| `GEMINI_MODEL` | Model name. Names change, set this when the default is gone | `gemini-3.5-flash-lite` |
| `LLM_MAX_CHARS`, `LLM_MAX_MESSAGES` | Size limits | 30000, 8 |
| `LLM_MAX_OUTPUT_TOKENS` | Reply limit | 600 |
| `LLM_RATE_PER_MINUTE` | Calls per minute for the whole proxy | 30 |
| `LLM_TIMEOUT_SECONDS` | Per call timeout | 60 |
| `LLM_PRICE_IN_PER_M`, `LLM_PRICE_OUT_PER_M` | Dollars per million tokens, to fill `cost_usd` (0 on the free tier) | 0, 0 |

Key rotation: a key that answers 429 (out of quota) rests for 60 seconds, a key that is refused (401, 403) rests for an hour, a server error (5xx) or a timeout moves on to the next key without resting the key. A bad request (other 4xx) is not retried on another key. The key that last worked is tried first.

Safety: keys and prompts are never logged (only status codes and the key number), keys are sent in a header and are hidden from `repr` of the settings, and the reply never contains a key. Prompts leave the machine on this path, so callers must send no private data.

NetworkPolicy: the tools pod is the only one with internet egress (ports 80 and 443). The pod receives only the keys it uses (`KEY1` to `KEY3` and the source tokens), not the whole `idea-secrets` secret.

## What the fetcher enforces, in order

1. Allow-list: https only, default port, no credentials, exact host match (`*.` prefix matches subdomains). Redirects are re-checked on every hop.
2. Cache lookup (Redis through `REDIS_URL`, in-memory fallback with the same interface; Redis errors at runtime degrade to memory).
3. robots.txt: fetched once per host, cached, honoured for our agent `IdeaGeneratorBot`. Hosts listed in `robots_exempt` (documented API hosts) skip it. A missing robots.txt (4xx) allows, an unreachable one (5xx, timeout) blocks.
4. Per-domain token bucket. Waits up to `max_wait_seconds`, otherwise answers 429.
5. Request with timeout, retries with exponential backoff (timeouts, network errors, 429 and 5xx, honouring `Retry-After`), and a streamed size limit.

Only successful (2xx) responses are cached. Nothing about callers is stored.

## Sanitiser (`app/sanitiser.py`)

Returns `text`, `removed` (kind plus a short sample) and `injection_suspected`. It handles:

- instructions aimed at models: "ignore previous instructions", "system prompt", "you are now", "reveal secrets", new instructions, and similar (the whole sentence is neutralised)
- role markers (`system:`, `<|im_start|>`, `[INST]`, `<<SYS>>`), tool call and function call syntax, attempts to close the envelope
- hidden HTML: comments, `display:none` and similar styles, `hidden` and `aria-hidden`, scripts, styles
- zero width and bidi characters, and full width look-alike letters (NFKC)
- markdown images (a leak channel) and `javascript:` links

`wrap_untrusted()` produces the envelope: `untrusted: true`, a notice, and a `delimited` string in `<untrusted_data>` tags.
The sanitiser is a filter, not a guarantee. M12 checks again, and models must only ever see the envelope.

## Connectors

| Source | API | Notes |
|---|---|---|
| `hackernews` | Algolia search; Firebase top stories when the query is blank | no key |
| `github` | REST search of repositories and issues | optional `GITHUB_TOKEN` for higher limits |
| `producthunt` | GraphQL v2 | needs `PRODUCTHUNT_TOKEN`, otherwise skipped cleanly. The API has no text search, so the query filters client side. |
| `reddit` | official JSON API | optional `REDDIT_TOKEN` switches to `oauth.reddit.com`. Without it the public host is used and its robots.txt currently blocks automated access, so expect `robots_disallowed`. |

Each returns `idea_schemas.Card` (`card_id` is `<source>:<native id>`, `content_hash` is a sha256 of title and text).
Every text field passes through the sanitiser. No schema change was needed.

## Configuration

`config/tools-config.yaml` (override with `TOOLS_CONFIG_PATH`): allow-list, `robots_exempt`, rate limits per domain,
cache TTLs, timeout, retries, backoff, size limit, redirect limit. Environment: `REDIS_URL`, `GITHUB_TOKEN`,
`PRODUCTHUNT_TOKEN`, `REDDIT_TOKEN`. Tokens are never stored in files. See `.env.example` at the repo root.

The User-Agent is generic: `IdeaGeneratorBot/1.0 (university course project, read only research)`.

## Run, test, build

```bash
# from services/tools
python -m pip install -r requirements.txt -e ../../libs/schemas
uvicorn app.main:app --port 8000
pytest -q                 # no real network, everything uses httpx MockTransport
ruff check . && mypy .

# from the repository root (the build context is the repo root)
docker build -f services/tools/Dockerfile -t idea-tools:$(git rev-parse --short HEAD) .
```

Tests: `tests/test_fetcher.py` (allow-list, robots, rate limit, cache, timeout and retry, size limit, empty source),
`tests/test_sanitiser.py` (patterns, hidden HTML, zero width, poisoned page), `tests/test_connectors.py` (parsing with
the sample responses in `tests/fixtures`), `tests/test_api.py` (endpoints end to end).

## NetworkPolicy note for M14

Only this pod should have egress to the internet. All other pods should be limited to in-cluster traffic and call
`http://tools:8000`. The image listens on port 8000, runs as uid 10001 and has a `/health` HEALTHCHECK.
