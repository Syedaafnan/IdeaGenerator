# Decision 0002: the verdict is computed by plain code (M11), models only score

Date: 2026-11-29

## Context

The project requires a GO, PIVOT, NO-GO or INSUFFICIENT EVIDENCE verdict that is reproducible and explainable. Language models are non-deterministic and can be steered by fetched text.

## Decision

Only the verdict service (M11) decides. Models (fine-tuned or hosted) return evidence-backed scores per dimension. Every score carries evidence ids, and with no evidence the scorer abstains. M11 applies the hard gates in order, the weights, T_go, T_no, the score floor and the confidence formula, with thresholds in a ConfigMap.

## Alternatives

- Let a model produce the final verdict. Rejected: not reproducible, not unit-testable, vulnerable to prompt injection.

## Consequences

Same input always gives the same verdict, and every gate and threshold edge has a unit test. Tuning changes configuration, not code.
