# M3 Orchestrator

Runs the Discover and Validate workflows as explicit state machines. `machine.py` lists every state and the only legal moves between them, so a workflow cannot skip a check (an illegal move raises). Every step is timed, retried where it makes sense, written to the run log and traced to AgenticOps.

## Validate (`POST /runs/validate`)

`created`, `checking_input`, `checking_cache`, `checking_budget`, `validating`, `deciding`, `saving`, `done`. Side exits: `blocked`, `awaiting_approval`, `failed`.

| Step | Module | If it fails |
|---|---|---|
| input rail | critic `/guard/input` | blocks injected input. If the rail is down the run fails (fails closed). |
| cache lookup | profile `/cache/verdict` (key: idea, profile version, rubric version) | a hit ends the run at once, nothing is recomputed. A cache that is down is skipped. |
| budget | critic `/budget/check`, agentops budget | over budget moves to `awaiting_approval` and waits. Above the hard cap the run fails. |
| validators | validators `/validate` (four agents in parallel) | the run fails with the reason. |
| challenge (optional) | critic `/challenge` | objections backed by evidence are passed on, others are dropped. A challenge skips the cache. |
| verdict | verdict `/verdict` (plain code) | the run fails. |
| cache store | profile `/cache/verdict` | a failed write is logged and ignored. |

Calls time out and retry with backoff on network errors, 429 and 5xx. Client errors are not retried.

`POST /runs/{id}/approve {"extra_usd": n}` continues a run that is waiting for approval. It does not repeat the input check.

## Discover (`POST /runs/discover`)

Checks the niche text with the input rail, asks the idea generator (`IDEATION_URL`, `POST /discover` with `{profile, niche, count}` returning `{ideas: [Idea]}`), then runs Validate for each idea (a few at a time, so the local model is not flooded) and ranks the results: GO, PIVOT, INSUFFICIENT EVIDENCE, NO-GO, then by score. One idea that fails does not sink the others.

## Progress

Runs execute in the background. `POST ...` returns `202 {run_id}`, add `?wait=true` to wait. `GET /runs/{id}` returns the state and the step log, the gateway polls it for live progress. `GET /runs` lists recent runs.

## Environment

`CRITIC_URL`, `VALIDATORS_URL`, `VERDICT_URL`, `PROFILE_URL`, `IDEATION_URL`, `AGENTOPS_URL` (optional). Defaults are the Kubernetes service names.

## Tests

```
pip install -r requirements.txt
pytest
```

The tests use fake downstream modules over a mocked HTTP layer.
