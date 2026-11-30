# M13 AgenticOps

Shows, limits and evaluates what the agents do. State is kept in one SQLite file (`AGENTOPS_DB`, default `/data/agentops.db`, mount a volume). Run a single replica.

## What it does

| Area | Endpoints | Notes |
|---|---|---|
| Tracing | `POST /traces`, `GET /runs`, `GET /runs/{id}/trace`, `GET /runs/{id}/replay` | Each step is a shared `TraceRecord` plus its full `input` and `output`. Storing the same step twice is ignored. |
| Replay command | `python -m agentops_service.replay RUN_ID` | Prints every step of a run in order, with timing, cost, errors, parents and evidence ids. |
| Budgets | `PUT /runs/{id}/budget`, `GET /runs/{id}/budget`, `POST /runs/{id}/budget/approve` | Spend is summed from the traces. States: `ok`, `warning` (from 80 percent), `needs_approval` (stop and ask). Approving adds extra budget. |
| Registry | `PUT /registry/{prompt\|rubric}/{name}`, `GET .../{name}?version=`, `GET .../{name}/versions`, `GET /registry/{kind}` | Every change is a new version with a SHA-256. Identical content is not stored again. |
| Evaluation | `POST /eval/confusion`, `POST /eval/compare` | Confusion matrix over GO, PIVOT, NO-GO and INSUFFICIENT EVIDENCE, accuracy, precision and recall per class, and the list of ideas predicted GO where experts said NO-GO. `compare` gives before and after. |
| Drift | `POST /drift` | Population stability index per dimension (source mix, niche mix, score buckets). Under 0.1 stable, 0.1 to 0.25 moderate, above 0.25 major. Feed it the counts from the knowledge base `/coverage`. |
| Dashboard | `GET /dashboard`, `GET /metrics` | Plain HTML page, no scripts, works offline. Totals, per agent table, recent runs linked to their replay. |

## Tests

```
pip install -r requirements.txt
pytest
```
