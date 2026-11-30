from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from profile_service.models import IdeaRow, IdeaVersion


class IdeaRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, idea_id: str) -> IdeaRow | None:
        return self.session.get(IdeaRow, idea_id)

    def create(self, idea_id: str, user_id: str) -> IdeaRow:
        row = IdeaRow(id=idea_id, user_id=user_id)
        self.session.add(row)
        self.session.flush()
        return row

    def add_next_version(
        self, idea_id: str, data: dict[str, Any], scores: list[dict[str, Any]]
    ) -> IdeaVersion:
        current = self.session.scalar(
            select(func.max(IdeaVersion.version)).where(IdeaVersion.idea_id == idea_id)
        )
        row = IdeaVersion(idea_id=idea_id, version=(current or 0) + 1, data=data, scores=scores)
        self.session.add(row)
        self.session.flush()
        return row

    def latest_version(self, idea_id: str) -> IdeaVersion | None:
        return self.session.scalar(
            select(IdeaVersion)
            .where(IdeaVersion.idea_id == idea_id)
            .order_by(IdeaVersion.version.desc())
            .limit(1)
        )

    def get_version(self, idea_id: str, version: int) -> IdeaVersion | None:
        return self.session.scalar(
            select(IdeaVersion).where(
                IdeaVersion.idea_id == idea_id, IdeaVersion.version == version
            )
        )

    def versions(self, idea_id: str) -> list[IdeaVersion]:
        return list(
            self.session.scalars(
                select(IdeaVersion)
                .where(IdeaVersion.idea_id == idea_id)
                .order_by(IdeaVersion.version)
            )
        )

    def latest_versions_for_user(self, user_id: str) -> list[IdeaVersion]:
        newest = (
            select(IdeaVersion.idea_id, func.max(IdeaVersion.version).label("v"))
            .group_by(IdeaVersion.idea_id)
            .subquery()
        )
        stmt = (
            select(IdeaVersion)
            .join(IdeaRow, IdeaRow.id == IdeaVersion.idea_id)
            .join(
                newest,
                (newest.c.idea_id == IdeaVersion.idea_id) & (newest.c.v == IdeaVersion.version),
            )
            .where(IdeaRow.user_id == user_id)
            .order_by(IdeaVersion.created_at.desc(), IdeaVersion.id.desc())
        )
        return list(self.session.scalars(stmt))
