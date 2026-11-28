"""Verdict Engine (M11). Plain deterministic code, no language model.

Pipeline for one request:
  1. Apply accepted objections (challenge) to the dimension scores.
  2. Hard gates in order: evidence, feasibility, risk, duplicate.
  3. Abstained dimensions give INSUFFICIENT EVIDENCE.
  4. Weighted score (0 to 100) and confidence.
  5. Thresholds: GO, PIVOT or NO-GO.
  6. Sensitivity check and what-if search (only for scored ideas).

Decisions that the spec leaves open (all documented in README.md):
  * Challenge is applied first, so the gates and the score see the adjusted scores.
  * A dimension that abstained gives INSUFFICIENT EVIDENCE naming it. If the duplicate
    gate needs the Differentiation score and it abstained, the same rule applies.
  * Objections on an abstained dimension are ignored (nothing to lower).
  * Confidence is the mean over all six dimension confidences (an abstained one counts
    with the confidence it reports, 0 by default).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from idea_schemas import (
    FLOOR_DIMENSIONS,
    Dimension,
    Flip,
    GateFacts,
    GateName,
    GateResult,
    Objection,
    Profile,
    Verdict,
    VerdictConfig,
    VerdictRequest,
    VerdictResult,
    WhatIf,
)

MAX_SCORE = 5.0
WHATIF_STEP = 0.5
_ORDER = {d: i for i, d in enumerate(Dimension)}


class EngineError(ValueError):
    """The request cannot be decided (bad input). Mapped to HTTP 422."""


class ConfigMismatch(EngineError):
    """The request pins a config version that is not the one loaded. Mapped to HTTP 409."""


@dataclass(frozen=True)
class DimState:
    """One dimension after the challenge step."""

    score: float | None
    confidence: float
    abstained: bool


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    score: float | None
    weakest: Dimension | None
    gates: tuple[GateResult, ...]
    reason: str


def _r(x: float) -> float:
    """Round away binary noise so exact thresholds compare exactly."""
    return round(x, 9)


# ---------------------------------------------------------------------------
# Step 1: challenge
# ---------------------------------------------------------------------------


def prepare_states(request: VerdictRequest, cfg: VerdictConfig) -> dict[Dimension, DimState]:
    """Check the six scores are present once each, then apply accepted objections."""
    seen: dict[Dimension, DimState] = {}
    for s in request.scores:
        if s.dimension in seen:
            raise EngineError(f"dimension {s.dimension.value} given more than once")
        seen[s.dimension] = DimState(
            score=None if s.abstained else s.score,
            confidence=s.confidence,
            abstained=s.abstained,
        )
    missing = [d.value for d in Dimension if d not in seen]
    if missing:
        raise EngineError(f"missing scores for: {', '.join(missing)}")
    return apply_objections(seen, request.objections, cfg)


def apply_objections(
    states: Mapping[Dimension, DimState],
    objections: list[Objection],
    cfg: VerdictConfig,
) -> dict[Dimension, DimState]:
    """Each accepted objection: score minus 0.5 (total at most 1.0), confidence minus 0.1."""
    counts: dict[Dimension, int] = {}
    for o in objections:
        if o.accepted:
            counts[o.dimension] = counts.get(o.dimension, 0) + 1
    out: dict[Dimension, DimState] = {}
    for dim in Dimension:
        st = states[dim]
        n = counts.get(dim, 0)
        if n == 0 or st.abstained or st.score is None:
            out[dim] = st
            continue
        penalty = min(n * cfg.objection_score_penalty, cfg.objection_max_penalty)
        out[dim] = DimState(
            score=_r(max(0.0, st.score - penalty)),
            confidence=_r(max(0.0, st.confidence - n * cfg.objection_confidence_penalty)),
            abstained=False,
        )
    return out


# ---------------------------------------------------------------------------
# Score and confidence
# ---------------------------------------------------------------------------


def weighted_score(scores: Mapping[Dimension, float], weights: Mapping[Dimension, float]) -> float:
    """Sum of weight x score, scaled to 0..100 (weights add to 100, scores are 0..5)."""
    return _r(sum(weights[d] * scores[d] for d in Dimension) / MAX_SCORE)


def overall_confidence(
    states: Mapping[Dimension, DimState], source_count: int, cfg: VerdictConfig
) -> float:
    mean_conf = sum(st.confidence for st in states.values()) / len(states)
    source_part = min(1.0, source_count / cfg.source_cap)
    return _r(cfg.confidence_score_weight * mean_conf + cfg.confidence_source_weight * source_part)


def shift_weight(
    weights: Mapping[Dimension, float], dim: Dimension, factor: float
) -> dict[Dimension, float] | None:
    """Multiply one weight by factor and share the difference over the others in proportion.

    Returns None when the weight cannot move (it is zero or all the others are zero).
    """
    w = weights[dim]
    others = sum(v for d, v in weights.items() if d != dim)
    if w == 0 or others == 0:
        return None
    new_w = w * factor
    scale = (sum(weights.values()) - new_w) / others
    return {d: (new_w if d == dim else v * scale) for d, v in weights.items()}


# ---------------------------------------------------------------------------
# Gates and thresholds
# ---------------------------------------------------------------------------


def _check_gates(
    states: Mapping[Dimension, DimState],
    facts: GateFacts,
    profile: Profile,
    cfg: VerdictConfig,
) -> tuple[list[GateResult], Decision | None]:
    """Run the gates in order. Returns the gates evaluated and a terminal decision if any fails."""
    gates: list[GateResult] = []

    def stop(verdict: Verdict, reason: str) -> tuple[list[GateResult], Decision | None]:
        return gates, Decision(verdict, None, None, tuple(gates), reason)

    # 1. Evidence
    ok = facts.source_count >= cfg.min_sources and facts.platform_count >= cfg.min_platforms
    detail = (
        f"{facts.source_count} sources on {facts.platform_count} platforms "
        f"(need {cfg.min_sources} on {cfg.min_platforms})"
    )
    gates.append(GateResult(gate=GateName.EVIDENCE, passed=ok, detail=detail))
    if not ok:
        return stop(Verdict.INSUFFICIENT, f"Evidence gate failed: {detail}.")

    # 2. Feasibility
    available = profile.available_hours
    if facts.estimated_hours <= available:
        gates.append(
            GateResult(
                gate=GateName.FEASIBILITY,
                passed=True,
                detail=f"needs {facts.estimated_hours:g} h, {available:g} h available",
            )
        )
    else:
        gap = facts.estimated_hours - available
        detail = (
            f"needs {facts.estimated_hours:g} h but only {available:g} h are available "
            f"(gap {gap:g} h)"
        )
        gates.append(GateResult(gate=GateName.FEASIBILITY, passed=False, detail=detail))
        return stop(Verdict.NO_GO, f"Feasibility gate failed: {detail}.")

    # 3. Risk
    if facts.risk_blockers:
        named = ", ".join(facts.risk_blockers)
        gates.append(GateResult(gate=GateName.RISK, passed=False, detail=f"blockers: {named}"))
        return stop(Verdict.NO_GO, f"Risk gate failed: blocker(s) {named}.")
    gates.append(GateResult(gate=GateName.RISK, passed=True, detail="no blockers"))

    # 4. Duplicate
    product = facts.duplicate_product
    if product is None:
        gates.append(GateResult(gate=GateName.DUPLICATE, passed=True, detail="no duplicate"))
        return gates, None
    diff = states[Dimension.DIFFERENTIATION]
    if diff.abstained or diff.score is None:
        gates.append(
            GateResult(
                gate=GateName.DUPLICATE,
                passed=False,
                detail=f"{product} exists and differentiation abstained, cannot judge",
            )
        )
        return stop(
            Verdict.INSUFFICIENT,
            f"Duplicate gate cannot be decided: {product} exists and the differentiation "
            "scorer abstained.",
        )
    if diff.score >= cfg.duplicate_differentiation_pass:
        gates.append(
            GateResult(
                gate=GateName.DUPLICATE,
                passed=True,
                detail=(
                    f"{product} exists but differentiation {diff.score:g} is at least "
                    f"{cfg.duplicate_differentiation_pass:g}"
                ),
            )
        )
        return gates, None
    detail = (
        f"{product} already exists and differentiation {diff.score:g} is below "
        f"{cfg.duplicate_differentiation_pass:g}"
    )
    gates.append(GateResult(gate=GateName.DUPLICATE, passed=False, detail=detail))
    return stop(Verdict.NO_GO, f"Duplicate gate failed: {detail}.")


def _weakest(scores: Mapping[Dimension, float], among: tuple[Dimension, ...]) -> Dimension:
    return min(among, key=lambda d: (scores[d], _ORDER[d]))


def classify(
    scores: Mapping[Dimension, float], score: float, cfg: VerdictConfig
) -> tuple[Verdict, Dimension, str]:
    """Thresholds. GO needs score >= T_go and no floor breach. Floor breach or T_no <= score < T_go
    is PIVOT. Below T_no is NO-GO. Returns the verdict, the weakest dimension and a reason."""
    breaches = tuple(d for d in FLOOR_DIMENSIONS if scores[d] < cfg.floor)
    if breaches:
        weakest = _weakest(scores, breaches)
    else:
        weakest = _weakest(scores, tuple(Dimension))
    if score < cfg.t_no:
        return (
            Verdict.NO_GO,
            weakest,
            f"Score {score:g} is below T_no {cfg.t_no:g}.",
        )
    if breaches:
        names = ", ".join(d.value for d in breaches)
        return (
            Verdict.PIVOT,
            weakest,
            f"Score {score:g} but below the floor {cfg.floor:g} on: {names}. "
            f"Weakest dimension: {weakest.value}.",
        )
    if score >= cfg.t_go:
        return Verdict.GO, weakest, f"Score {score:g} is at or above T_go {cfg.t_go:g}."
    return (
        Verdict.PIVOT,
        weakest,
        f"Score {score:g} is between T_no {cfg.t_no:g} and T_go {cfg.t_go:g}. "
        f"Weakest dimension: {weakest.value}.",
    )


def decide(
    states: Mapping[Dimension, DimState],
    weights: Mapping[Dimension, float],
    facts: GateFacts,
    profile: Profile,
    cfg: VerdictConfig,
) -> Decision:
    """Gates, abstain check, score, confidence check, thresholds."""
    gates, terminal = _check_gates(states, facts, profile, cfg)
    if terminal is not None:
        return terminal

    abstained = [d.value for d in Dimension if states[d].abstained]
    if abstained:
        return Decision(
            Verdict.INSUFFICIENT,
            None,
            None,
            tuple(gates),
            f"Scorer(s) abstained for lack of evidence: {', '.join(abstained)}.",
        )

    scores = {d: states[d].score for d in Dimension}
    clean = {d: s for d, s in scores.items() if s is not None}
    score = weighted_score(clean, weights)

    conf = overall_confidence(states, facts.source_count, cfg)
    if conf < cfg.abstain_confidence:
        return Decision(
            Verdict.INSUFFICIENT,
            score,
            None,
            tuple(gates),
            f"Confidence {conf:g} is below {cfg.abstain_confidence:g}.",
        )

    verdict, weakest, reason = classify(clean, score, cfg)
    return Decision(verdict, score, weakest, tuple(gates), reason)


# ---------------------------------------------------------------------------
# Sensitivity and what-if
# ---------------------------------------------------------------------------


def _states_with(
    states: Mapping[Dimension, DimState], dim: Dimension, score: float
) -> dict[Dimension, DimState]:
    new = dict(states)
    new[dim] = replace(states[dim], score=_r(score))
    return new


def sensitivity(
    states: Mapping[Dimension, DimState],
    weights: Mapping[Dimension, float],
    facts: GateFacts,
    profile: Profile,
    cfg: VerdictConfig,
    base: Verdict,
) -> list[Flip]:
    """Recompute with every weight moved up and down, and the least confident score moved
    by plus and minus one point. Return the runs whose verdict differs from the base."""
    flips: list[Flip] = []

    for dim in Dimension:
        for sign, label in ((1, "+"), (-1, "-")):
            factor = 1.0 + sign * cfg.sensitivity_weight_delta
            shifted = shift_weight(weights, dim, factor)
            if shifted is None:
                continue
            d = decide(states, shifted, facts, profile, cfg)
            if d.verdict != base:
                pct = f"{cfg.sensitivity_weight_delta * 100:g}"
                flips.append(
                    Flip(
                        change=(
                            f"{dim.value} weight {label}{pct}% "
                            f"({weights[dim]:g} to {shifted[dim]:g})"
                        ),
                        verdict=d.verdict,
                    )
                )

    candidates = [d for d in Dimension if states[d].score is not None]
    if candidates:
        weakest_conf = min(candidates, key=lambda d: (states[d].confidence, _ORDER[d]))
        current = states[weakest_conf].score
        assert current is not None
        for sign, label in ((1, "+"), (-1, "-")):
            delta = sign * cfg.sensitivity_score_delta
            moved = min(MAX_SCORE, max(0.0, current + delta))
            if moved == current:
                continue
            d = decide(_states_with(states, weakest_conf, moved), weights, facts, profile, cfg)
            if d.verdict != base:
                flips.append(
                    Flip(
                        change=(
                            f"least confident score ({weakest_conf.value}) "
                            f"{label}{abs(delta):g} ({current:g} to {moved:g})"
                        ),
                        verdict=d.verdict,
                    )
                )
    return flips


def find_what_if(
    states: Mapping[Dimension, DimState],
    weights: Mapping[Dimension, float],
    facts: GateFacts,
    profile: Profile,
    cfg: VerdictConfig,
    base: Decision,
    base_borderline: bool,
) -> WhatIf | None:
    """Smallest single-dimension increase (steps of 0.5 up to 5.0) that changes the verdict.

    Smallest increase first. At the same increase the weakest dimension is tried first, then
    the dimension order. A GO that is only borderline counts as changed once it is a stable GO.
    An INSUFFICIENT EVIDENCE verdict has no what-if (a score change cannot fix missing evidence).
    A stable GO needs no change.
    """
    if base.verdict is Verdict.INSUFFICIENT:
        return None
    if base.verdict is Verdict.GO and not base_borderline:
        return None

    scored = [d for d in Dimension if states[d].score is not None]
    order = sorted(scored, key=lambda d: (states[d].score, _ORDER[d]))
    steps = int(round(MAX_SCORE / WHATIF_STEP))
    for k in range(1, steps + 1):
        inc = k * WHATIF_STEP
        for dim in order:
            current = states[dim].score
            assert current is not None
            target = _r(current + inc)
            if target > MAX_SCORE:
                continue
            new_states = _states_with(states, dim, target)
            d = decide(new_states, weights, facts, profile, cfg)
            if d.verdict is Verdict.INSUFFICIENT or d.score is None:
                continue
            if base.verdict is Verdict.GO:
                changed = d.verdict is Verdict.GO and not sensitivity(
                    new_states, weights, facts, profile, cfg, Verdict.GO
                )
            else:
                changed = d.verdict != base.verdict
            if changed:
                return WhatIf(
                    dimension=dim,
                    from_score=current,
                    to_score=target,
                    resulting_verdict=d.verdict,
                    resulting_score=d.score,
                )
    return None


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def evaluate(request: VerdictRequest, cfg: VerdictConfig) -> VerdictResult:
    if request.config_version is not None and request.config_version != cfg.version:
        raise ConfigMismatch(
            f"request pins config {request.config_version} but {cfg.version} is loaded"
        )
    states = prepare_states(request, cfg)
    weights = cfg.weights[request.profile.goal]
    facts = request.gate_facts
    profile = request.profile

    base = decide(states, weights, facts, profile, cfg)
    confidence = overall_confidence(states, facts.source_count, cfg)

    flips: list[Flip] = []
    what_if: WhatIf | None = None
    if base.score is not None and base.verdict is not Verdict.INSUFFICIENT:
        flips = sensitivity(states, weights, facts, profile, cfg, base.verdict)
    borderline = bool(flips)
    if base.verdict is not Verdict.INSUFFICIENT:
        what_if = find_what_if(states, weights, facts, profile, cfg, base, borderline)

    explanation = base.reason
    if borderline:
        listed = "; ".join(f"{f.change} gives {f.verdict.value}" for f in flips)
        explanation += f" BORDERLINE: {listed}."

    ids = {e for s in request.scores for e in s.evidence_ids}
    ids.update(e for o in request.objections if o.accepted for e in o.evidence_ids)

    return VerdictResult(
        verdict=base.verdict,
        score=None if base.score is None else round(base.score, 4),
        confidence=round(confidence, 4),
        gates=list(base.gates),
        weakest_dimension=base.weakest,
        borderline=borderline,
        flips=flips,
        what_if=what_if,
        explanation=explanation,
        evidence_ids=sorted(ids),
        profile_version=profile.version,
        rubric_version=",".join(sorted({s.rubric_version for s in request.scores})),
        config_version=cfg.version,
    )
