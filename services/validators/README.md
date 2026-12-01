# M9 Validation agents

Four scorers run in parallel over evidence from the knowledge base. Each has its own search query, its own rubric dimensions and its own failure path. The verdict engine (M11) takes their output, and no model decides the verdict.

| Agent | Dimensions | Search idea |
|---|---|---|
| demand_pain | demand | the problem the target user has |
| competition_differentiation | competition, differentiation | existing alternatives to the idea |
| feasibility_learning | feasibility, learning | how to build it |
| risk | risk | legal, privacy and platform terms |

## `POST /validate`

Input: `{idea, profile, run_id?}` (shared schemas). For each agent it searches the knowledge base (`KB_URL`), then asks the scoring model service (`SCORER_URL`) once per dimension. Evidence ids in every score point at real cards. Output (`ValidationBundle`): six `DimensionScore` in the order demand, competition, differentiation, feasibility, risk, learning, the `GateFacts`, the evidence cited, and a report per agent (latency, who served the score, errors).

If an agent fails (knowledge base or scorer down), only its dimensions abstain, with the reason, and the other agents still count. Each agent writes one trace to AgenticOps (`AGENTOPS_URL`, optional, best effort, never breaks a run).

## Gate facts (computed in code, no model)

- `source_count`: distinct cards in the evidence. `platform_count`: distinct platforms.
- `estimated_hours`: from the idea.
- `risk_blockers`: keyword rules for regulated or harmful areas (medical diagnosis, financial services, biometrics, children's data, covert tracking). A simple heuristic, listed in `facts.py` so it can be defended and extended.
- `duplicate_product`: the title of a retrieved GitHub project whose title and features overlap the idea by at least 50 percent (Jaccard on content words).

## Environment

`KB_URL` (default `http://kb:8000`), `SCORER_URL` (default `http://scorer:8000`), `AGENTOPS_URL` (optional).

## Tests

```
pip install -r requirements.txt
pytest
```

The tests use a fake knowledge base and scorer behind a mocked HTTP layer. They cover the order of scores, parallel execution, failure isolation, trace emission and the gate facts.
