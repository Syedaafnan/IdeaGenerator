# M12 Critic and Guardrails

Stops unsupported claims and manipulation. All checks are deterministic code, so results are repeatable and testable. A language model can be added later behind the same endpoints without changing the contract.

## What it does

| Endpoint | Purpose |
|---|---|
| `POST /claims/check` | Each claim must cite evidence ids. A claim is supported only if at least half of its key words appear in the cited evidence and every number in the claim appears there too. No evidence, unknown ids, wrong numbers and unrelated evidence all mean unsupported. |
| `POST /challenge` | The Skeptic's objections are checked the same way. An objection backed by evidence is accepted (M11 then lowers the matching score by 0.5, at most 1.0, and its confidence by 0.1). An unsupported objection is discarded. Output uses the shared `Objection` schema. |
| `POST /guard/input` | Input rail for user text. Blocks instructions aimed at the model, over-long input and hidden text, removes emails and phone numbers (the project stores no private data), normalises Unicode tricks before scanning. |
| `POST /guard/evidence` | Second layer after the Tool Layer sanitiser: fetched text is data, never instructions. Poisoned text is dropped from the evidence set. |
| `POST /budget/check` | States the projected cost and returns `allow`, `needs_approval` (over budget, waits for the user) or `deny` (above 3 times the budget, even when approved). |
| `GET /health`, `GET /ready` | Probes. |

## Tests

```
pip install -r requirements.txt
pytest
```

Covers each claim status, objection acceptance, injection samples, Unicode tricks, private data redaction, the budget edges and the API.
