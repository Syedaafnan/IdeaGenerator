from __future__ import annotations

from uuid import uuid4

from idea_schemas.models import Dimension, DimensionScore, Idea
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from profile_service.errors import ConflictError, NotFoundError
from profile_service.models import IdeaVersion
from profile_service.repositories import IdeaRepository
from profile_service.schemas import (
    CompareOut,
    CompareRow,
    CompareSide,
    DimensionCell,
    IdeaIn,
    IdeaOut,
)

_RETRIES = 3


def to_idea_out(version: IdeaVersion) -> IdeaOut:
    return IdeaOut(
        idea_id=version.idea_id,
        version=version.version,
        idea=Idea.model_validate(version.data),
        scores=[DimensionScore.model_validate(s) for s in version.scores],
        created_at=version.created_at,
    )


class IdeaService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.ideas = IdeaRepository(session)

    def create_or_version(self, user_id: str, body: IdeaIn) -> IdeaOut:
        """A new idea gets version 1. An existing idea_id of the same user gets a new version."""
        idea_id = body.idea_id or uuid4().hex
        idea = Idea(
            idea_id=idea_id,
            title=body.title,
            description=body.description,
            target_user=body.target_user,
            core_features=body.core_features,
            estimated_hours=body.estimated_hours,
        )
        data = idea.model_dump(mode="json")
        scores = [s.model_dump(mode="json") for s in body.scores]
        for _ in range(_RETRIES):
            try:
                existing = self.ideas.get(idea_id)
                if existing is None:
                    self.ideas.create(idea_id, user_id)
                elif existing.user_id != user_id:
                    raise ConflictError("idea_id is already used")
                row = self.ideas.add_next_version(idea_id, data, scores)
                self.session.commit()
            except IntegrityError:
                self.session.rollback()
                continue
            return to_idea_out(row)
        raise ConflictError("idea was changed by another request, try again")

    def list_latest(self, user_id: str) -> list[IdeaOut]:
        return [to_idea_out(v) for v in self.ideas.latest_versions_for_user(user_id)]

    def versions(self, user_id: str, idea_id: str) -> list[IdeaOut]:
        self._owned(user_id, idea_id)
        return [to_idea_out(v) for v in self.ideas.versions(idea_id)]

    def compare(self, user_id: str, a_id: str, b_id: str) -> CompareOut:
        a = self._latest(user_id, a_id)
        b = self._latest(user_id, b_id)
        a_scores = {s.dimension: s for s in a.scores}
        b_scores = {s.dimension: s for s in b.scores}
        rows = []
        for dim in Dimension:
            cell_a, cell_b = _cell(a_scores.get(dim)), _cell(b_scores.get(dim))
            delta = None
            if cell_a and cell_b and cell_a.score is not None and cell_b.score is not None:
                delta = round(cell_a.score - cell_b.score, 4)
            rows.append(CompareRow(dimension=dim, a=cell_a, b=cell_b, delta=delta))
        return CompareOut(a=_side(a), b=_side(b), dimensions=rows)

    def _owned(self, user_id: str, idea_id: str) -> None:
        row = self.ideas.get(idea_id)
        if row is None or row.user_id != user_id:
            raise NotFoundError("idea not found")

    def _latest(self, user_id: str, idea_id: str) -> IdeaOut:
        self._owned(user_id, idea_id)
        version = self.ideas.latest_version(idea_id)
        if version is None:
            raise NotFoundError("idea not found")
        return to_idea_out(version)


def _cell(score: DimensionScore | None) -> DimensionCell | None:
    if score is None:
        return None
    return DimensionCell(
        score=score.score,
        confidence=score.confidence,
        evidence_ids=score.evidence_ids,
        abstained=score.abstained,
    )


def _side(idea: IdeaOut) -> CompareSide:
    return CompareSide(idea_id=idea.idea_id, version=idea.version, title=idea.idea.title)
