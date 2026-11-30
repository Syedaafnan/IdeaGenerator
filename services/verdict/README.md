# Verdict Engine (M11)

Plain deterministic code. No language model is called here. Models only give evidence-backed dimension scores, and this service turns them into GO, PIVOT, NO-GO or INSUFFICIENT EVIDENCE. Same input always gives the same output.

## API

| Method and path | Body | Returns |
|---|---|---|
| `POST /verdict` | `VerdictRequest` | `VerdictResult` |
| `POST /whatif` | `VerdictRequest` | `WhatIf` or `null` |
| `GET /health` | | `{"status": "ok"}` |
| `GET /ready` | | 200 when the config loads, 503 otherwise |

Errors: 422 for a bad request (missing or repeated dimension), 409 when the request pins a `config_version` that is not the loaded one. Models come from `libs/schemas` (`idea_schemas`).

## Decision flow (`app/engine.py`)

1. **Challenge.** Each accepted objection lowers the matching score by 0.5 (at most 1.0 per dimension, never below 0) and its confidence by 0.1. Unaccepted objections are discarded. Objections on an abstained dimension are ignored.
2. **Gates, in order.** The first failure decides.
   - Evidence: at least 3 sources on at least 2 platforms, else INSUFFICIENT EVIDENCE.
   - Feasibility: `estimated_hours <= weekly_hours x weeks_available`, else NO-GO with the hours gap.
   - Risk: any blocker gives NO-GO naming it.
   - Duplicate: `duplicate_product` set gives NO-GO naming it, unless Differentiation is at least 3.
3. **Abstain rule (our choice, the spec is silent).** If any dimension abstained, the verdict is INSUFFICIENT EVIDENCE naming it. If the duplicate gate needs Differentiation and it abstained, the same rule applies.
4. **Score.** `sum(weight x score) / 5`, 0 to 100. Weights come from the goal.
5. **Confidence.** `0.7 x mean(dimension confidences) + 0.3 x min(1, sources / 5)`. Below 0.5 gives INSUFFICIENT EVIDENCE (the score is still returned). Exactly 0.5 is decided.
6. **Thresholds.** Below T_no (50): NO-GO. Floor breach on any of the first five dimensions (score below 1.5), or T_no <= score < T_go (70): PIVOT, naming the weakest dimension (the lowest breaching one if there is a breach). Otherwise GO. Learning is not checked against the floor. Exactly 70, 50 and 1.5 are on the passing side.
7. **Sensitivity** (scored ideas only). Each of the six weights moved by +20 percent and -20 percent with the difference shared over the others in proportion, and the least confident score moved by +1 and -1 (clamped to 0..5, ties go to the first dimension). Any run with a different verdict is listed in `flips` and sets `borderline`.
8. **What-if.** Smallest single-dimension increase in steps of 0.5 up to 5.0 that changes the verdict. At equal increase the weakest dimension is tried first. For a borderline GO the change must also make it a stable GO. A stable GO and INSUFFICIENT EVIDENCE have no what-if. `from_score` is the score after the challenge.

## Config

`VERDICT_CONFIG_PATH` points to a YAML or JSON file with the `VerdictConfig` fields. Without it the built-in default (version `v1`) is used. `config/verdict-config.yaml` is the same default and is what a Kubernetes ConfigMap should mount.

## Run and test

From the repository root, with the project venv:

```sh
.venv/Scripts/python.exe -m pytest services/verdict
cd services/verdict && ../../.venv/Scripts/python.exe -m uvicorn app.main:app --port 8000
```

Docker (build context is the repository root, because the image installs `libs/schemas`):

```sh
docker build -f services/verdict/Dockerfile -t idea/verdict:<sha> .
```

Dependencies are pinned in `requirements-runtime.txt` (image) and `requirements.txt` (adds test-only packages).

## Tests

`tests/` covers every gate (pass and fail, order), threshold edges, the confidence formula and its 0.5 edge, each goal's weights, challenge penalties and the cap, sensitivity (stable and borderline), what-if, determinism, the API, config loading and the worked example from the project description (70.5 GO, about 69.9 PIVOT, 73.5 after Competition 2.0 to 3.0).
