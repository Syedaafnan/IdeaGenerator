# M2 Profile, Session and Cache

FastAPI service with a layered backend: `api/` (routes) calls `services/` (rules and
transactions) calls `repositories/` (SQLAlchemy). Shared shapes (`Profile`, `Idea`,
`DimensionScore`, `VerdictResult`) come from `libs/schemas`.

## Configuration (environment variables only)

| Variable | Required | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | yes | SQLAlchemy URL, for example `postgresql+psycopg2://user:pass@host:5432/db` |
| `JWT_SECRET` | yes | Signing secret for tokens, at least 32 characters |
| `JWT_TTL_MINUTES` | no | Token lifetime, default 60 |
| `REDIS_URL` | no | If unset, an in-memory cache with the same interface is used |
| `CACHE_TTL_SECONDS` | no | Default verdict cache lifetime, default 86400 |

No keys or passwords are stored in files. See the repo `.env.example` for names.

## Run

```
pip install -r requirements.txt ../../libs/schemas
alembic upgrade head          # creates the tables (run as a Job or init step in Kubernetes)
uvicorn profile_service.main:app_factory --factory --port 8000
```

## Endpoints

| Method and path | Auth | Purpose |
| --- | --- | --- |
| `POST /auth/signup`, `POST /auth/login` | no | Returns a bearer token (argon2 salted hashes, HS256 JWT) |
| `GET /profile`, `PUT /profile` | yes | `PUT` always creates a new version. `profile_id` and `version` are set by the server. `GET /profile?version=N` reads an old one |
| `GET /ideas`, `POST /ideas` | yes | Latest version of each idea. Posting an existing `idea_id` adds a version. Scores are optional and need evidence ids |
| `GET /ideas/{id}/versions` | yes | All versions of one idea |
| `POST /runs`, `GET /runs/{id}`, `PATCH /runs/{id}` | yes | A run records the profile version, idea version and rubric version it used |
| `GET /history` | yes | Past runs, newest first (`limit`, `offset`) |
| `GET /compare?a=&b=` | yes | Two ideas on all six dimensions from stored scores, with per dimension delta |
| `GET /cache/verdict`, `PUT /cache/verdict` | no | Verdict cache, see below |
| `GET /cache/stats` | no | `hits`, `misses`, `sets`, `hit_ratio`, `backend` |
| `GET /health`, `GET /ready` | no | Liveness, and readiness (checks the database) |

Cache endpoints are for other modules inside the cluster (M3), so they are not behind user
tokens. Restrict them with a NetworkPolicy.

## Cache

Key: `verdict:{idea_id}:{profile_version}:{rubric_version}`. A new profile version or a new
rubric version gives a different key, so it is a miss. `GET /cache/verdict` answers with the
header `X-Cache: HIT` (200 and the verdict) or `X-Cache: MISS` (404). `PUT` checks that the
versions inside the verdict equal the versions in the key. If Redis is down, reads count as a
miss and writes return 503.

## Tests and checks

```
pip install -r requirements-dev.txt ../../libs/schemas
pytest
ruff check .
mypy
```

Tests use SQLite in memory and an in-memory cache or fakeredis, so no servers are needed.
A migration test checks that Alembic matches the models.

## Docker

Build context is the repo root:

```
docker build -f services/profile/Dockerfile -t idea-profile:<git-sha> .
```

Multi-stage, `python:3.12-slim`, runs as non-root user 10001, has a `HEALTHCHECK`.

## Tests against real Postgres

```sh
docker exec kb-test-pg psql -U postgres -c 'create database profile_test'
PROFILE_TEST_DATABASE_URL=postgresql+psycopg2://postgres:test@127.0.0.1:55432/profile_test pytest
```

Every test starts on an empty schema. The Alembic upgrade and downgrade test runs against Postgres too.
