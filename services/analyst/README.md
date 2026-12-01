# M7 Niche and Trend Analyst

Groups the cards in the knowledge base into named niches, builds a monthly time series per niche, labels each niche, and lists market gaps with the cards that show them. It is plain code (no language model), so the same cards and the same config always give the same result. M8 (ideas) and M9 (scorers) read from it.

## What it does

1. Reads every card and its stored embedding from the `kb_cards` table of M6. Nothing is re-embedded.
2. Clusters the embeddings with spherical k-means (numpy, seeded). Clusters under `min_cluster_size` are dissolved into the nearest one.
3. Names each niche from its most distinctive words (class based TF-IDF over titles and text).
4. Marks each card as a **launch** (GitHub repo, Show HN, Launch HN), a **mention** (Ask HN, Stack Exchange question) or **other**. A mention that matches a cue phrase ("how do I", "looking for", "frustrating" and so on) counts as a **complaint**.
5. Builds a monthly series (launches, mentions, total) over the last `window_months` months, counted back from the newest card.
6. Labels the trend. Growth compares the last 6 months with the 6 before, as a share of all new cards so a busy month overall does not look like growth.

| Label | Meaning |
|---|---|
| `rising` | growth at least `rising_growth` and at least `min_recent_cards` recent cards |
| `saturated` | at least `saturated_min_launches` launches, launches are at least half of launches plus mentions, and not rising |
| `flat` | enough data, neither of the above |
| `insufficient_data` | fewer than `min_window_cards` dated cards in the last 12 months. The analyst says so instead of guessing |

7. Builds a gap list. A niche is a gap when it has at least `gap_min_demand` mentions and no single source supplies more than `gap_max_source_share` of its cards. Score is `demand / (demand + launches + 5)`, scaled down when fewer than `gap_min_sources` sources are present, plus a bonus when the niche is rising. Each gap carries up to `gap_evidence_items` evidence items (`ev:<card_id>`, complaints first, newest first, spread over sources), `n_sources`, `n_platforms` and `meets_evidence_gate` (3 or more sources on 2 or more platforms, the same bar as the M11 evidence gate).

All thresholds live in `config/analyst.json` and its `version` is returned with every analysis, so a score can cite `analyst-config@v1`.

## API

| Endpoint | Returns |
|---|---|
| `GET /health`, `GET /ready` | liveness, and database reachability |
| `GET /analysis` | version of the analysis and config, card counts, window, label counts, warnings |
| `POST /refresh` | recompute from the current cards |
| `GET /niches?label=&source=&limit=` | niches, largest first |
| `GET /niches/{id}`, `/series`, `/features` | one niche, its monthly series, its features |
| `POST /niches/for-cards` | `{"card_ids": [...]}` gives the niches of those cards (for example M6 hits) |
| `GET /trends` | niches grouped by label |
| `GET /gaps?niche_id=&gate_only=&limit=` | gaps with evidence |

Features for the scorers use the rubric names: `n_sources`, `n_platforms`, `complaint_count`, `trend_growth`.

## Run

```
DATABASE_URL=postgresql://user:password@host:5432/db uvicorn analyst_service.main:create_app --factory
```

| Env | Meaning |
|---|---|
| `DATABASE_URL` | Postgres that holds `kb_cards` (required) |
| `ANALYST_CONFIG` | path to another config file (optional) |
| `ANALYST_SNAPSHOT` | path of a JSON file where the last analysis is kept, for example on an emptyDir or PVC (optional) |

The analysis is computed on the first request (about 2 seconds for 5000 cards) and kept in memory. It is read only on the database. Port 8000 in the container.

## Tests

```
pip install -r requirements.txt
pytest
ruff check . && ruff format --check . && mypy analyst_service tests
```

Tests use a small synthetic card set and no database.

## Known limits

- Niche quality depends on the cards. In the first real run (5028 cards) about a dozen niches were plain programming questions from Stack Exchange, because the collection queries pulled many developer questions. Niches from one source only are flagged in `warnings` and never become gaps, but developer help topics that also appear on GitHub can still show up as gaps.
- Product niches (invoicing, budgeting, habit tracking) are mostly launches in this data, so they tend to be `saturated` or `rising` and rarely produce gaps. More Ask HN and complaint sources would help.
- The `launch` and `mention` split and the complaint cues are simple rules from source and title, not a model.
- The cluster count `k` is fixed in the config. It is not tuned automatically.
- Results are kept in memory (and optionally a snapshot file), not written to Postgres tables. The Niche and Gap models are local to this service. Moving them into `libs/schemas` needs agreement with Syeda Afnan.
