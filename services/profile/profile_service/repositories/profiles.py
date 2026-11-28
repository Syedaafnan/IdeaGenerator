from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from profile_service.models import ProfileVersion


class ProfileRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def latest(self, user_id: str) -> ProfileVersion | None:
        return self.session.scalar(
            select(ProfileVersion)
            .where(ProfileVersion.user_id == user_id)
            .order_by(ProfileVersion.version.desc())
            .limit(1)
        )

    def get(self, user_id: str, version: int) -> ProfileVersion | None:
        return self.session.scalar(
            select(ProfileVersion).where(
                ProfileVersion.user_id == user_id, ProfileVersion.version == version
            )
        )

    def add_next_version(self, user_id: str, data: dict[str, Any]) -> ProfileVersion:
        """Insert the next version number. A concurrent writer hits the unique constraint."""
        current = self.session.scalar(
            select(func.max(ProfileVersion.version)).where(ProfileVersion.user_id == user_id)
        )
        row = ProfileVersion(user_id=user_id, version=(current or 0) + 1, data=data)
        self.session.add(row)
        self.session.flush()
        return row
