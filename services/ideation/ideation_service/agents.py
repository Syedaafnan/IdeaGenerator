"""The three agents. All of them are plain, repeatable code. A language model could write the
idea text later (the Draft shape stays the same), but every claim must keep its evidence ids.

Ideator      turns a market gap into ideas that cite the gap evidence and fit the student's hours.
Gap Analyst  adds complaints and missing features from the knowledge base and finds competitors.
Skeptic      argues against an idea with evidence. The critic (M12) keeps only objections that
             their own evidence supports.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field

from idea_schemas import Evidence, Idea, Profile

from ideation_service.clients import GapItem, ObjectionIn, Retriever, SearchHit
from ideation_service.models import Competitor, Draft, DroppedIdea, IdeationConfig
from ideation_service.textutil import (
    first_sentence,
    keywords,
    kind_of,
    likely_role,
    overlap,
    problem_phrase,
    risk_sentence,
)


def estimate_hours(n_features: int, cfg: IdeationConfig) -> float:
    return cfg.base_hours + cfg.hours_per_feature * n_features


def _idea_id(gap_id: str, problem: str) -> str:
    return "idea-" + hashlib.sha1(f"{gap_id}|{problem}".encode()).hexdigest()[:10]


class Ideator:
    def __init__(self, cfg: IdeationConfig) -> None:
        self.cfg = cfg

    def draft(self, gap: GapItem, profile: Profile) -> tuple[list[Draft], list[DroppedIdea]]:
        anchors: list[tuple[str, Evidence, set[str]]] = []
        roots = [t.strip().lower()[:5] for t in gap.niche_name.split(",") if len(t.strip()) >= 4]
        for ev in gap.evidence:
            problem = problem_phrase(first_sentence(ev.snippet))
            kw = set(keywords(problem, self.cfg.min_keyword_len))
            if not problem or not kw:
                continue
            if roots and not any(r in problem.lower() for r in roots):
                continue  # a card that landed in the niche but is about something else
            if any(len(kw & other) / len(kw | other) > 0.6 for _, _, other in anchors):
                continue  # nearly the same problem as an earlier card
            anchors.append((problem, ev, kw))

        label = " & ".join(t.strip().title() for t in gap.niche_name.split(",")[:2])
        role = (
            likely_role([e.snippet for e in gap.evidence]) or f"people working on {label.lower()}"
        )
        available = profile.available_hours
        drafts: list[Draft] = []
        dropped: list[DroppedIdea] = []
        for i, (problem, ev, _) in enumerate(anchors[: self.cfg.ideas_per_gap]):
            related = [anchors[(i + j) % len(anchors)] for j in (1, 2) if len(anchors) > j]
            sources = [(problem, ev)] + [(p, e) for p, e, _ in related if e is not ev]
            sources = sources[: self.cfg.max_features]
            while len(sources) > 1 and estimate_hours(len(sources), self.cfg) > available:
                sources.pop()
            hours = estimate_hours(len(sources), self.cfg)
            idea = Idea(
                idea_id=_idea_id(gap.gap_id, problem),
                title=f"{label} helper: {problem}",
                description=(
                    f"A focused tool for {role} who run into this: '{problem}'. "
                    f"Built from {len(gap.evidence)} cited mentions in the niche "
                    f"'{gap.niche_name}', which has {gap.demand} mentions and "
                    f"{gap.launches} launches."
                ),
                target_user=role,
                core_features=[f"Handles: {p}" for p, _ in sources],
                estimated_hours=hours,
            )
            if hours > available:
                dropped.append(
                    DroppedIdea(
                        idea=idea,
                        gap_id=gap.gap_id,
                        round=0,
                        reason=(
                            f"needs about {hours:.0f} hours for one feature but the student "
                            f"has {available:.0f}"
                        ),
                        objection_evidence_ids=[],
                    )
                )
                continue
            drafts.append(
                Draft(
                    idea=idea,
                    gap_id=gap.gap_id,
                    niche_name=gap.niche_name,
                    gap_score=gap.gap_score,
                    problem=problem,
                    keywords=sorted(set(keywords(problem, self.cfg.min_keyword_len))),
                    gap_evidence_ids=[e.evidence_id for _, e in sources],
                )
            )
        return drafts, dropped

    def revise(
        self,
        draft: Draft,
        competitor_texts: list[str],
        pool_texts: list[str],
        profile: Profile,
    ) -> Draft | None:
        """Narrow the idea with a word from the complaints that no competitor mentions.
        Returns None when no such word is left, so the idea cannot be saved."""
        blocked = set(draft.keywords) | set(draft.focus_terms)
        for text in competitor_texts:
            blocked |= set(keywords(text, self.cfg.min_keyword_len))
        counts: Counter[str] = Counter()
        for text in pool_texts:
            counts.update(set(keywords(text, self.cfg.min_keyword_len)) - blocked)
        if not counts:
            return None
        term = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        features = list(draft.idea.core_features)
        hours = draft.idea.estimated_hours or 0.0
        if hours + self.cfg.hours_per_feature <= profile.available_hours:
            features.append(f"Focus on {term}")
            hours += self.cfg.hours_per_feature
        idea = draft.idea.model_copy(
            update={
                "title": f"{draft.idea.title} (focus: {term})",
                "description": (
                    f"{draft.idea.description} Differentiator: it focuses on '{term}', "
                    "which the competitors found do not mention."
                ),
                "core_features": features,
                "estimated_hours": hours,
            }
        )
        return draft.model_copy(
            update={
                "idea": idea,
                "keywords": sorted({*draft.keywords, term}),
                "focus_terms": [*draft.focus_terms, term],
            }
        )


@dataclass
class Enrichment:
    complaints: list[SearchHit] = field(default_factory=list)
    competitors: list[Competitor] = field(default_factory=list)
    evidence: dict[str, Evidence] = field(default_factory=dict)
    competitor_texts: list[str] = field(default_factory=list)
    pool_texts: list[str] = field(default_factory=list)


class GapAnalyst:
    def __init__(self, retriever: Retriever, cfg: IdeationConfig) -> None:
        self.retriever = retriever
        self.cfg = cfg

    def enrich(self, draft: Draft, gap: GapItem) -> Enrichment:
        query = " ".join([draft.problem, *draft.focus_terms])
        hits = self.retriever.search(query, self.cfg.search_k)
        out = Enrichment()
        for ev in gap.evidence:
            out.evidence[ev.evidence_id] = ev
            out.pool_texts.append(ev.snippet)
        for hit in hits:
            text = f"{hit.title} {hit.evidence.snippet}"
            share = overlap(draft.keywords, text, self.cfg.min_keyword_len)
            out.evidence[hit.evidence.evidence_id] = hit.evidence
            if kind_of(hit.source, hit.title) == "launch":
                if share >= self.cfg.competitor_overlap:
                    out.competitors.append(
                        Competitor(
                            evidence_id=hit.evidence.evidence_id,
                            card_id=hit.card_id,
                            title=hit.title,
                            url=hit.url,
                            overlap=round(share, 3),
                        )
                    )
                    out.competitor_texts.append(text)
            elif share >= 0.3 and hit.evidence.evidence_id not in draft.gap_evidence_ids:
                out.complaints.append(hit)
                out.pool_texts.append(hit.evidence.snippet)
        out.competitors.sort(key=lambda c: (-c.overlap, c.evidence_id))
        return out

    def add_missing_features(self, draft: Draft, found: Enrichment, profile: Profile) -> Draft:
        """Use extra complaints from the knowledge base as extra cited needs (once)."""
        if draft.extra_evidence_ids or not found.complaints:
            return draft
        features = list(draft.idea.core_features)
        hours = draft.idea.estimated_hours or 0.0
        extra: list[str] = []
        for hit in found.complaints[:3]:
            extra.append(hit.evidence.evidence_id)
            problem = problem_phrase(hit.title)
            fits = hours + self.cfg.hours_per_feature <= profile.available_hours
            if problem and len(features) < self.cfg.max_features and fits:
                features.append(f"Handles: {problem}")
                hours += self.cfg.hours_per_feature
        idea = draft.idea.model_copy(update={"core_features": features, "estimated_hours": hours})
        return draft.model_copy(update={"idea": idea, "extra_evidence_ids": extra})


class Skeptic:
    """Argues against an idea. Every objection names the evidence it stands on."""

    def object(self, draft: Draft, found: Enrichment) -> list[ObjectionIn]:
        objections: list[ObjectionIn] = []
        if found.competitors:
            top = found.competitors[:3]
            objections.append(
                ObjectionIn(
                    dimension="competition",
                    text="Existing products: " + "; ".join(c.title[:80] for c in top),
                    evidence_ids=[c.evidence_id for c in top],
                )
            )
        cited = [*draft.gap_evidence_ids, *draft.extra_evidence_ids]
        pool = [found.evidence[i] for i in cited if i in found.evidence]
        pool += [found.evidence[c.evidence_id] for c in found.competitors]
        for ev in pool:
            sentence = risk_sentence(ev.snippet)
            if sentence:
                objections.append(
                    ObjectionIn(
                        dimension="risk",
                        text=f"Risk: {sentence}",
                        evidence_ids=[ev.evidence_id],
                    )
                )
                break
        return objections
