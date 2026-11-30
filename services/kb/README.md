# M6 Knowledge Base

Searchable memory of idea cards and the source of every piece of evidence. Postgres with pgvector holds the cards. Search is hybrid: dense vectors plus full text, fused with reciprocal rank fusion, then optionally reranked by a cross encoder.

## Pieces

- Embeddings: `BAAI/bge-small-en-v1.5` (384 dimensions) through fastembed on CPU.
- Rerank: `Xenova/ms-marco-MiniLM-L-6-v2` cross encoder through fastembed on CPU.
- Storage: table `kb_cards` with an HNSW cosine index on `embedding` and a GIN index on a generated `tsvector`.
- Filters on every search: `sources`, `platforms`, `niches`, `date_from`, `date_to`.
- Citations: every hit carries its `card_id` and a ready `Evidence` object (`evidence_id` is `ev:<card_id>`), so scorers cite evidence ids that point back to a card.
- Coverage and freshness: `GET /coverage` returns counts per source, platform and niche, oldest and newest dates, share older than a year, hours since the last fetch and a `stale` flag (more than 7 days).

## API

`POST /cards` (batch upsert, embeds on the way in), `GET /cards/{card_id}`, `POST /search`, `GET /coverage`, `GET /health`, `GET /ready` (checks the database).

`POST /search` body: `{"query": "...", "k": 5, "mode": "hybrid|vector|text", "rerank": true, "filters": {...}}`.

## Concurrency limit

Embedding a query and reranking its candidates run ONNX models, and each run needs a large temporary buffer. Four searches at once used so much memory that the pod was killed by its memory limit (exit 137). The service now protects itself: searches and card uploads (which embed too) pass through a gate that lets only a few run at a time and makes the others wait. The health and ready probes never wait.

| Setting | Meaning | Default |
|---|---|---|
| `KB_MAX_CONCURRENT_SEARCHES` | how many searches or uploads may run at once | 1 |
| `KB_SEARCH_QUEUE_TIMEOUT_SECONDS` | how long a request waits for a slot | 120 |

A request that waits longer than the timeout is refused with `503` and `Retry-After: 5`, so a pile up cannot grow without limit. Callers (the validators already serialise their own searches) should treat that as "try again shortly". `/ready` also reports `searches_in_flight` and `searches_waiting`. Raise the limit to 2 only after watching the pod memory under load (`kubectl top`). Known: the idle pod uses about 2.1 GiB, and four searches at once went over the pod memory limit. The extra memory of one search was not measured. A search that fails still releases its slot. Tests: `tests/test_gate.py`.

## Relevance floor

A nearest neighbour search always returns k cards, even for a niche that has no cards. Without a floor, every idea gets "evidence" and the evidence gate downstream can never say INSUFFICIENT EVIDENCE. Search therefore drops candidates that are not close enough to the query. The response says how many it dropped (`dropped_below_floor`) and which limit was used (`floor`), so an empty result is explainable: `count: 0` with `dropped_below_floor > 0` means "cards exist but none is relevant".

| Results are | Judged by | Setting | Default |
|---|---|---|---|
| reranked (the default) | cross encoder score of `Xenova/ms-marco-MiniLM-L-6-v2` (a logit, about -11 for unrelated to +9 for a direct answer) | `KB_MIN_RERANK_SCORE` | -7.0 |
| not reranked, mode `vector` or `hybrid` | vector cosine of `BAAI/bge-small-en-v1.5` (0 to 1) | `KB_MIN_VECTOR_SCORE` | 0.60 (weak, see below) |
| not reranked, mode `text` | no floor (a keyword score has no absolute scale) | none | none |

A card found only by the text list has no vector score and does not pass the vector floor.

CALIBRATION (2026-11-29, `eval/relevance_calibration.py`, snapshot of 5028 cards, 24 retrieval queries plus the 30 draft ideas of `eval/validate_set.yaml` in two query styles). Share of queries that keep at least 3 cards (what the evidence gate needs) at a rerank floor of -7 and -6:

| Query group | cards expected | floor -7 | floor -6 |
|---|---|---|---|
| retrieval queries (short, natural) | yes | 0.88 | 0.83 |
| clear GO ideas, demand style | yes | 0.75 | 0.38 |
| clear GO ideas, competition style | yes | 0.12 | 0.00 |
| thin evidence ideas, demand style | no | 0.14 | 0.00 |
| thin evidence ideas, competition style | no | 0.00 | 0.00 |

What this says: the vector cosine does not separate the groups (thin evidence queries reach 0.79, real ones start at 0.65), so its floor only removes garbage. The cross encoder does separate them for demand style queries, and -7 keeps the most real evidence while nearly emptying the thin groups. Competition style queries ("existing tool alternative <title> <features>") lose almost every card even for clear GO ideas, so callers should send short natural queries. The numbers rest on a draft idea set and one query shape. Re-run the script after the human check of `validate_set.yaml`.

### Query shapes that work with the floor

The cross encoder scores a query by its words. An idea title is a product name, while the cards are people describing problems, so a title keeps few cards at the default floor, and a description written in the users' own words keeps many. Measured on 2026-11-29 on 23 draft ideas with cards and 7 thin evidence ideas (share of queries that keep at least 3 cards):

| Query shape | Floor | Cards exist | No cards |
|---|---|---|---|
| `<user> struggle with <title>. <description>` | -7 | 0.78 | 0.14 |
| the same | -8 | 0.91 | 0.29 |
| `<title>` only | -7 | 0.30 | 0.00 |
| `<title>` only | -9 | 0.61 | 0.00 |
| `existing tool alternative <title> <features>` (old keyword string) | -7 | 0.17 | 0.00 |
| short natural question as a person would ask it (24 retrieval queries) | -7 | 0.88 | not tested |

Rules that follow:

- For demand evidence send the description in the users' own words (the long form) and keep the default floor (-7).
- For a title only query, send `min_rerank_score: -9` in the request. At -9 a title keeps cards for 0.61 of real ideas and for none of the thin ones, while the default -7 would drop most of them.
- Do not paste a keyword string or a feature list into the query, and do not add instructions ("existing tool alternative ...").
- An empty result (`count: 0`, `dropped_below_floor` above 0) is an answer, not an error: the evidence is not there. Callers must treat it as "no evidence" and abstain, not retry with a looser query.
- Do not lower the floor to get cards back for a thin niche. That is exactly what the floor prevents.
- When a caller needs products (competitors, duplicates), filter the returned cards to product platforms (`github`, Show HN and Launch HN titles) instead of hoping the query returns only products.

`eval/relevance_calibration.py --shapes` prints the full table. The recommendation for each validator agent is in `docs/code-review-findings.md` (appendix).

A request can set its own limits (`min_vector_score`, `min_rerank_score`) or switch the floor off (`apply_floor: false`). The retrieval evaluation runs without the floor by default so its numbers stay comparable with earlier runs. Add `--floor` to measure with it.

Tests: `tests/test_floor.py` (including a thin-evidence query that must return nothing) and one test against real Postgres. Run the Postgres tests on a separate empty database: the fixture runs `TRUNCATE kb_cards`.

```
docker exec kb-test-pg psql -U postgres -c "create database kb_test"
KB_TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/kb_test pytest
```

## Run

```
DATABASE_URL=postgresql://user:password@host:5432/db uvicorn kb_service.main:create_app --factory
DATABASE_URL=... python -m kb_service.load ../../jobs/ingestion/snapshots/cards.jsonl
```

The table is created on start. Loading is safe to repeat.

## Tests

```
pip install -r requirements.txt
pytest                                   # in-memory store, no database needed
KB_TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/kb_test pytest   # use a separate database, the fixture truncates kb_cards   # adds Postgres tests
```

Start a test database with `docker run -d -p 55432:5432 -e POSTGRES_PASSWORD=test pgvector/pgvector:pg16`.

## Retrieval quality

`eval/retrieval_eval.py` measures recall at 5 and MRR on hand-written queries for vector only, text only, hybrid and hybrid plus rerank. See `eval/README.md`.
