"""The Discover idea loop: draft, enrich, object, check, revise or drop. At most 3 rounds."""

from __future__ import annotations

from dataclasses import dataclass

from idea_schemas import Dimension, Evidence, Objection, Profile

from ideation_service.agents import Enrichment, GapAnalyst, Ideator, Skeptic
from ideation_service.clients import Critic, GapItem, GapSource, Retriever
from ideation_service.guard import (
    FEATURE_PREFIX,
    EvidenceGuard,
    GuardedRetriever,
    claims_for,
    guard_gap,
    to_checks,
)
from ideation_service.models import (
    DiscoverRequest,
    DiscoverResponse,
    Draft,
    DroppedIdea,
    IdeationConfig,
    RankedIdea,
    RoundLog,
    TraceStep,
)
from ideation_service.textutil import keywords


def pick_gaps(gaps: list[GapItem], profile: Profile, hint: str | None, limit: int) -> list[GapItem]:
    """Gaps that pass the evidence gate, matching the niche wish, best fit for the profile first."""
    wanted = keywords(hint, 3) if hint else []
    interests = [i.lower() for i in profile.interests]

    def text_of(g: GapItem) -> str:
        return f"{g.niche_name} {g.summary}".lower()

    chosen = [g for g in gaps if g.meets_evidence_gate]
    if wanted:
        chosen = [g for g in chosen if any(w in text_of(g) for w in wanted)]
    chosen.sort(
        key=lambda g: (
            -sum(1 for i in interests if i in text_of(g)),
            -g.gap_score,
            g.gap_id,
        )
    )
    return chosen[:limit]


def fit_score(draft: Draft, gap: GapItem, profile: Profile, evidence: dict[str, Evidence]) -> float:
    """0 to 1 from the gap strength, the student's interests and skills and spare hours."""
    text = f"{draft.niche_name} {draft.idea.title} {draft.idea.description}".lower()
    interest = 1.0 if any(i.lower() in text for i in profile.interests) else 0.0
    pool = " ".join(
        evidence[i].snippet.lower()
        for i in [*draft.gap_evidence_ids, *draft.extra_evidence_ids]
        if i in evidence
    )
    skills = [s.lower() for s in profile.skills]
    skill = sum(1 for s in skills if s in pool or s in text) / len(skills) if skills else 0.0
    hours = draft.idea.estimated_hours or 0.0
    margin = max(0.0, 1.0 - hours / profile.available_hours)
    score = 0.35 * min(1.0, gap.gap_score) + 0.3 * interest + 0.15 * skill + 0.2 * margin
    return round(score, 4)


@dataclass
class ClaimStats:
    checked: int = 0
    removed: int = 0


class IdeaGenerator:
    def __init__(
        self,
        gap_source: GapSource,
        retriever: Retriever,
        critic: Critic,
        cfg: IdeationConfig,
    ) -> None:
        self.gap_source = gap_source
        self.retriever = retriever
        self.critic = critic
        self.cfg = cfg
        self.ideator = Ideator(cfg)
        self.skeptic = Skeptic()

    def discover(self, req: DiscoverRequest) -> DiscoverResponse:
        profile = req.profile
        rounds = min(req.rounds, self.cfg.max_rounds)
        trace: list[TraceStep] = []
        guard = EvidenceGuard(self.critic)
        analyst = GapAnalyst(GuardedRetriever(self.retriever, guard), self.cfg)
        stats = ClaimStats()
        found_gaps = self.gap_source.gaps(limit=50)
        picked = pick_gaps(found_gaps.gaps, profile, req.niche_hint, self.cfg.max_gaps)
        gaps = []
        for g in picked:  # fetched text is data: screen it before any agent reads it
            clean = guard_gap(g, guard)
            if clean.evidence:
                gaps.append(clean)
            else:
                trace.append(
                    TraceStep(
                        agent="critic",
                        action="evidence_guard",
                        detail=f"{g.gap_id}: all of its evidence was blocked, gap skipped",
                    )
                )
        trace.append(
            TraceStep(
                agent="gap_analyst",
                action="select_gaps",
                detail=f"{len(picked)} of {len(found_gaps.gaps)} gaps pass the evidence gate and "
                f"match the request, {len(gaps)} still have clean evidence",
            )
        )
        response = DiscoverResponse(
            ideas=[],
            ranked=[],
            dropped=[],
            rounds_used=0,
            gaps_considered=[g.gap_id for g in gaps],
            profile_version=profile.version,
            analysis_version=found_gaps.analysis_version,
            config_version=self.cfg.version,
            trace=trace,
        )
        if not gaps:
            response.note = (
                "No market gap with enough evidence (3 sources on 2 platforms) matches this "
                "request, so no ideas are proposed."
                if not picked
                else "Every matching gap lost all its evidence to the evidence guard, so no ideas "
                "are proposed."
            )
            response.evidence_screened = guard.screened
            response.evidence_dropped = guard.dropped
            return response

        survivors: list[RankedIdea] = []
        used_rounds = 0
        for gap in gaps:
            drafts, too_big = self.ideator.draft(gap, profile)
            response.dropped += too_big
            trace.append(
                TraceStep(
                    agent="ideator",
                    action="draft",
                    detail=f"{gap.gap_id}: {len(drafts)} ideas, {len(too_big)} too big for "
                    f"{profile.available_hours:.0f} hours",
                )
            )
            for draft in drafts:
                ranked, dropped, rounds_here = self._debate(
                    draft, gap, profile, rounds, trace, analyst, stats
                )
                used_rounds = max(used_rounds, rounds_here)
                if ranked:
                    survivors.append(ranked)
                if dropped:
                    response.dropped.append(dropped)

        trace.append(
            TraceStep(
                agent="critic",
                action="evidence_guard",
                detail=f"{guard.screened} texts screened, {len(guard.dropped)} dropped as "
                f"instructions to a model",
            )
        )
        response.evidence_screened = guard.screened
        response.evidence_dropped = guard.dropped
        response.claims_checked = stats.checked
        response.claims_removed = stats.removed
        response.trace = trace
        survivors.sort(key=lambda r: (-r.fit_score, r.idea.idea_id))
        response.ranked = survivors[: req.max_ideas]
        response.ideas = [r.idea for r in response.ranked]
        response.rounds_used = used_rounds
        if not response.ranked:
            response.note = "Every idea was defeated by evidence or did not fit the profile."
        return response

    def _debate(
        self,
        draft: Draft,
        gap: GapItem,
        profile: Profile,
        rounds: int,
        trace: list[TraceStep],
        analyst: GapAnalyst,
        stats: ClaimStats,
    ) -> tuple[RankedIdea | None, DroppedIdea | None, int]:
        log: list[RoundLog] = []
        evidence_pool: dict[str, Evidence] = {}
        accepted_all: list[Objection] = []
        found = Enrichment()
        last_round = 0
        for number in range(1, rounds + 1):
            last_round = number
            found = analyst.enrich(draft, gap)
            evidence_pool.update(found.evidence)
            if number == 1:
                draft = analyst.add_missing_features(draft, found, profile)
            objections = self.skeptic.object(draft, found)
            checked = self.critic.challenge(objections, list(found.evidence.values()))
            accepted = [o for o in checked if o.accepted]
            accepted_all = accepted
            competition = next((o for o in accepted if o.dimension == Dimension.COMPETITION), None)
            n_comp = len(competition.evidence_ids) if competition else 0
            trace.append(
                TraceStep(
                    agent="skeptic",
                    action=f"round_{number}",
                    detail=f"{draft.idea.idea_id}: {len(objections)} objections, "
                    f"{len(accepted)} kept by the critic, {n_comp} competitors cited",
                )
            )
            if n_comp < self.cfg.defeat_competitors:
                log.append(
                    RoundLog(
                        round=number,
                        competitors=len(found.competitors),
                        objections=checked,
                        action="kept",
                        note="no objection strong enough to defeat the idea",
                    )
                )
                return self._finish(
                    draft, gap, profile, found, accepted_all, log, number, stats, trace
                )
            revised = (
                self.ideator.revise(draft, found.competitor_texts, found.pool_texts, profile)
                if number < rounds
                else None
            )
            if revised is None:
                reason = (
                    f"{n_comp} existing products cover this and no differentiator is left"
                    if number < rounds
                    else f"{n_comp} existing products still cover this after {rounds} rounds"
                )
                log.append(
                    RoundLog(
                        round=number,
                        competitors=len(found.competitors),
                        objections=checked,
                        action="dropped",
                        note=reason,
                    )
                )
                assert competition is not None
                return (
                    None,
                    DroppedIdea(
                        idea=draft.idea,
                        gap_id=gap.gap_id,
                        round=number,
                        reason=reason,
                        objection_evidence_ids=competition.evidence_ids,
                    ),
                    number,
                )
            log.append(
                RoundLog(
                    round=number,
                    competitors=len(found.competitors),
                    objections=checked,
                    action="revised",
                    note=f"narrowed with the focus '{revised.focus_terms[-1]}'",
                )
            )
            draft = revised
        # not reached: the last round always returns above
        return self._finish(draft, gap, profile, found, accepted_all, log, last_round, stats, trace)

    def _finish(
        self,
        draft: Draft,
        gap: GapItem,
        profile: Profile,
        found: Enrichment,
        objections: list[Objection],
        log: list[RoundLog],
        round_number: int,
        stats: ClaimStats,
        trace: list[TraceStep],
    ) -> tuple[RankedIdea | None, DroppedIdea | None, int]:
        """Check the idea's own claims with the critic. Unsupported needs are removed. An idea whose
        problem statement, or every need, is not supported by its evidence is dropped."""
        claims = claims_for(draft)
        checks = to_checks(claims, self.critic.check_claims(claims, list(found.evidence.values())))
        stats.checked += len(checks)
        bad = {c.claim_id for c in checks if c.status != "supported"}
        idea = draft.idea
        features = [
            f for n, f in enumerate(idea.core_features, start=1) if f"feature-{n}" not in bad
        ]
        removed = len(idea.core_features) - len(features)
        stats.removed += removed
        trace.append(
            TraceStep(
                agent="critic",
                action="claim_check",
                detail=f"{idea.idea_id}: {len(checks)} claims checked, {len(bad)} unsupported, "
                f"{removed} features removed",
            )
        )
        reason = None
        if "problem" in bad:
            reason = "its problem statement is not supported by the evidence it cites"
        elif not any(f.startswith(FEATURE_PREFIX) for f in features):
            reason = "none of the needs it handles is supported by the evidence it cites"
        if reason is not None:
            return (
                None,
                DroppedIdea(
                    idea=idea,
                    gap_id=gap.gap_id,
                    round=round_number,
                    reason=reason,
                    objection_evidence_ids=[],
                ),
                round_number,
            )
        if removed:
            hours = max(
                self.cfg.base_hours,
                (idea.estimated_hours or 0.0) - removed * self.cfg.hours_per_feature,
            )
            draft = draft.model_copy(
                update={
                    "idea": idea.model_copy(
                        update={"core_features": features, "estimated_hours": hours}
                    )
                }
            )
        ranked = self._survivor(draft, gap, profile, found, objections, log)
        return ranked.model_copy(update={"claim_checks": checks}), None, round_number

    def _survivor(
        self,
        draft: Draft,
        gap: GapItem,
        profile: Profile,
        found: Enrichment,
        objections: list[Objection],
        log: list[RoundLog],
    ) -> RankedIdea:
        cited = [*draft.gap_evidence_ids, *draft.extra_evidence_ids]
        cited += [c.evidence_id for c in found.competitors]
        for o in objections:
            cited += o.evidence_ids
        evidence = [found.evidence[i] for i in dict.fromkeys(cited) if i in found.evidence]
        score = fit_score(draft, gap, profile, found.evidence)
        return RankedIdea(
            idea=draft.idea,
            gap_id=gap.gap_id,
            niche_name=gap.niche_name,
            fit_score=score,
            gap_evidence_ids=draft.gap_evidence_ids,
            extra_evidence_ids=draft.extra_evidence_ids,
            competitors=found.competitors,
            objections=objections,
            debate=log,
            evidence=evidence,
            reason=(
                f"Gap in '{gap.niche_name}': {gap.demand} mentions against {gap.launches} "
                f"launches across {gap.n_sources} sources ({gap.trend_label}). "
                f"{len(found.competitors)} similar products found."
            ),
        )


__all__ = ["IdeaGenerator", "fit_score", "pick_gaps"]
