# M1 API Gateway

The only entrance for the web UI. It checks who is calling, limits how often, validates every input, starts and follows runs, and forwards the rest to the internal services. It keeps no database. Run state lives in the orchestrator (M3) and user data in M2.

## What it does

| Concern | How |
|---|---|
| Auth | Sign up and log in are forwarded to M2, which hashes passwords and signs tokens. For every other call the gateway asks M2 once per token (cached for `TOKEN_CACHE_SECONDS`) so a bad or expired token gives 401. |
| Rate limits | Sliding window in memory: `RATE_LIMIT_PER_MINUTE` per user (or per IP when anonymous), and a stricter `AUTH_RATE_LIMIT_PER_MINUTE` per IP on sign up and login. 429 with `Retry-After`. Counted per pod. |
| Input validation | Every body is checked with a strict model (extra fields refused, lengths, ranges, goal and dimension names) before it goes deeper. Oversized bodies get 413. |
| Progress | `GET /api/runs/{id}/events` is a server sent event stream (`step`, `approval_request`, `result`, `error`, `done`, with keepalives). |
| Errors | A refusal from a service below 500 is passed on with its reason. A service that is down becomes 502 or 504 with a short message and no internal details. |
| Ops | `/health`, `/ready` (checks the services it needs), `/metrics` (Prometheus text), `X-Request-ID` on every response. |

## API

| Method and path | Purpose |
|---|---|
| `POST /api/auth/signup`, `POST /api/auth/login` | token from M2 |
| `GET, PUT /api/profile` | profile (each `PUT` makes a new version) |
| `GET, POST /api/ideas`, `GET /api/ideas/{id}/versions` | saved ideas and their versions |
| `GET /api/history`, `GET /api/compare?a=&b=` | past runs, two ideas on six dimensions |
| `POST /api/runs/discover` | `{niche_hint?, max_ideas, budget_usd?}` returns 202 `{run_id}`. 409 if no profile is saved |
| `POST /api/runs/validate` | `{idea, idea_id?, budget_usd?, estimated_cost_usd?}` returns 202 `{run_id}` |
| `GET /api/runs/{id}`, `GET /api/runs/{id}/events` | state and live progress |
| `POST /api/runs/{id}/approval` | `{approve}`. Approve gives the run `APPROVAL_EXTRA_USD` more budget. Decline spends nothing more and the UI stops following |
| `POST /api/runs/{id}/challenge` | `{claim, dimension, evidence_ids, idea, idea_id?}` starts a new Validate run with the objection and returns its `run_id` |
| `POST /api/runs/{id}/record` | `{idea, idea_id?}` saves a FINISHED validation: the idea as a new version with its six scores, and a history row in M2. The verdict and the scores are read from the orchestrator, never from the client (extra fields are refused with 422), so the history cannot be forged. 409 if the run is not finished or has no verdict, 404 if it is not the student's. Call it once per run: the gateway keeps no state, so a second call adds a second row and version |
| `GET /api/config` | `mode` (`direct` or `orchestrator`) and whether Validate is available |

The events stream needs the `Authorization` header, so browsers read it with `fetch`, not `EventSource`.

## Two modes

- **orchestrator** (`ORCHESTRATOR_URL` set): runs are M3 runs. M3 has no push channel, so the gateway polls `GET /runs/{id}` every `POLL_SECONDS` and sends every new step as an event, then the result. The run id the browser sees is `<m3 run id>-<tag>` where the tag is an HMAC of the user id (key `RUN_ID_SECRET`). Any replica can check ownership, so no run table is needed and the gateway scales out. A challenge is a new Validate run carrying the objection (the critic keeps it only if the cited evidence supports it).
- **direct** (no `ORCHESTRATOR_URL`, `IDEATION_URL` set): only Discover works. The gateway calls M8 itself and replays M8's trace as events once the call returns (not live). Runs are in this pod's memory, so use one replica. Validate, approval and challenge answer 501.

## Environment

| Variable | Meaning |
|---|---|
| `PROFILE_URL` | M2 base URL (required) |
| `ORCHESTRATOR_URL` | M3 base URL (orchestrator mode) |
| `IDEATION_URL` | M8 base URL (direct mode) |
| `RUN_ID_SECRET` | shared by all replicas, signs run ids (set it in the Secret) |
| `RATE_LIMIT_PER_MINUTE`, `AUTH_RATE_LIMIT_PER_MINUTE` | defaults 120 and 10 |
| `MAX_BODY_BYTES`, `TOKEN_CACHE_SECONDS`, `UPSTREAM_TIMEOUT`, `DISCOVER_TIMEOUT` | defaults 100000, 30, 20, 240 |
| `APPROVAL_EXTRA_USD`, `POLL_SECONDS` | defaults 1.0 and 0.7 |
| `CORS_ORIGINS` | comma separated, only needed when the UI is on another origin |

Port 8000 in the container. The image runs as uid 10001 and writes nothing outside `/tmp`, so it works with a read only root filesystem.

## Tests

```
pip install -r requirements.txt
pytest
ruff check . && ruff format --check . && mypy gateway_service tests
```

The tests use fakes for M2, M3 and M8 behind `httpx.MockTransport` (login, token cache, limits, validation, SSE, ownership, signed run ids, polling, approval, challenge).

## Known limits

- Rate limit counters are per pod, so with N replicas a client can make up to N times the limit.
- M3 has no endpoint to cancel a run, so a declined approval leaves the run paused inside M3.
- M3 does not ask clarifying questions yet, so `/answers` and `/whatif` answer 501 in orchestrator mode.
- The token check costs one call to M2 per token every `TOKEN_CACHE_SECONDS`.
