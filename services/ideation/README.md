# M8 Idea Generator agents

Proposes ideas that fit a student profile, built from market gaps and backed by evidence. Three agents debate each idea for at most 3 rounds. Ideas that evidence defeats are dropped. Survivors are ranked and returned with their evidence ids, ready for the Validate workflow (M9 to M11).

The agents are plain, repeatable code. The idea text is assembled from the cited cards. A language model could write nicer text later without changing the shapes, but every claim must keep its evidence ids.

## Guards (M12)

Fetched text is data, and every claim needs its evidence. Two checks run through the critic (M12). A critic that is down gives a 502, never unchecked ideas.

| Check | Where | What happens |
|---|---|---|
| Evidence guard (`POST /guard/evidence`) | every gap evidence text and every knowledge base hit, before an agent reads it | Text that gives orders to a model is dropped. It cannot become an idea, a feature, a competitor or an objection. A gap whose evidence is all blocked is skipped. Each text is screened once per request. |
| Claim check (`POST /claims/check`) | each surviving idea: its problem statement and every "Handles:" feature, each citing the evidence of the idea | An unsupported feature is removed and its hours are taken off. An idea whose problem statement, or every need, is unsupported is dropped with the reason. |

Not checked on purpose: "Focus on ..." features (differentiation suggestions, not statements about the evidence) and the figures in the description (mentions, launches), which come from the analyst (M7), not from card text.

The response reports `evidence_screened`, `evidence_dropped` (ids), `claims_checked` and `claims_removed`, each ranked idea carries its `claim_checks`, and the trace has `evidence_guard` and `claim_check` steps.

## Agents

| Agent | What it does |
|---|---|
| Ideator | Takes a gap from M7 and drafts up to `ideas_per_gap` ideas. Each idea is anchored on a real complaint card (the problem is the card title without "how do I" style openers). Cards that do not mention the niche are skipped. Features are trimmed so the estimated hours (`base_hours` + `hours_per_feature` per feature) fit the student's available hours. An idea that cannot fit even one feature is dropped at round 0. |
| Gap Analyst | Searches M6 for complaints and competitors of the idea. Extra complaints become cited features. A launch (GitHub repo, Show HN, Launch HN) whose words cover at least `competitor_overlap` of the idea keywords is a competitor. |
| Skeptic | Argues against the idea with evidence: a competition objection that names the competitors found, and a risk objection when the cited cards mention privacy, legal, tax and similar concerns. |
| Critic (M12) | Keeps only objections that their own evidence supports. Unsupported objections are discarded and cannot defeat an idea. |

## The debate (at most 3 rounds)

```
for each idea, round 1..3:
    Gap Analyst enriches it from M6
    Skeptic objects, M12 checks the objections against the evidence
    fewer than defeat_competitors accepted competitors  -> kept
    otherwise, rounds left and a differentiator exists   -> Ideator narrows it ("focus: <word>")
    otherwise                                            -> dropped, with the competitor evidence ids
```

A differentiator is a word from the complaints that none of the competitors mention. Adding it lowers the overlap, so a narrowed idea can pass in a later round. Accepted objections that do not defeat an idea (for example risk) stay on the idea so M11 can use them.

## API

| Endpoint | Purpose |
|---|---|
| `POST /discover` | `{"profile": {...}, "niche": "invoice", "count": 5, "rounds": 3}` (the orchestrator's names `niche` and `count`, or `niche_hint` and `max_ideas`). Returns `ideas` (plain shared `Idea` objects, what M3 reads), `ranked` (the same ideas with evidence, competitors, objections and debate, what the UI shows), `dropped`, `rounds_used`, the trace steps and the versions (profile, analysis, config) |
| `GET /config` | the active limits |
| `GET /health`, `GET /ready` | ready only when M7, M6 and M12 answer |

Each `ranked` item has `idea` (the shared `Idea` shape), `gap_id`, `gap_evidence_ids` (at least one), `extra_evidence_ids`, `competitors`, `objections` (with `accepted` and evidence ids), `debate` (one entry per round), `evidence` (every cited item, ready for the critic and the scorers), `fit_score` (0 to 1) and a short `reason`.

When no gap passes the evidence gate (3 sources on 2 platforms) or matches the request, `ideas` and `ranked` are empty and `note` says why. It never invents ideas without evidence. A dependency that is down gives HTTP 502.

Ranking: `0.35 * gap_score + 0.3 * interest match + 0.15 * skill match + 0.2 * spare hours`.

## Run

```
ANALYST_URL=http://analyst:8000 KB_URL=http://kb:8000 CRITIC_URL=http://critic:8000 \
  uvicorn ideation_service.main:create_app --factory
```

| Env | Meaning |
|---|---|
| `ANALYST_URL` | M7 base URL (required) |
| `KB_URL` | M6 base URL (required) |
| `CRITIC_URL` | M12 base URL (required) |
| `IDEATION_CONFIG` | path of another config file (optional) |

Port 8000 in the container. Limits live in `config/ideation.json` (`max_rounds` is capped at 3). The config version is returned with every response.

## Tests

```
pip install -r requirements.txt
pytest
ruff check . && ruff format --check . && mypy ideation_service tests
```

The tests use fakes for M7, M6 and M12. The fake critic applies the same rule as the real one (half of the objection words must appear in the cited evidence). A manual run against the real services on the 5028 collected cards is described in `CLAUDE_NOTES.md`.

## Known limits

- Idea text is assembled by rules, so titles repeat the wording of the complaint cards. It reads plainer than model text.
- Competitor detection is keyword overlap against the top search hits, not a model judgement.
- Feasibility is handled by trimming features to the hours, not by an objection, because the critic only keeps objections that cite card evidence.
- Idea quality depends on the gaps from M7, which depend on the card collection.
- Caching by profile version and rubric version is the orchestrator's job. This service returns the versions it used.
