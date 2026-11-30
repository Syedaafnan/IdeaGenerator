from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from profile_service.models import RunRow


class RunRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(
        self,
        *,
        user_id: str,
        mode: str,
        idea_id: str | None,
        idea_version: int | None,
        profile_version: int,
        rubric_version: str,
        status: str,
        verdict: str | None,
        result: dict[str, Any] | None,
    ) -> RunRow:
        row = RunRow(
            user_id=user_id,
            mode=mode,
            idea_id=idea_id,
            idea_version=idea_version,
            profile_version=profile_version,
            rubric_version=rubric_version,
            status=status,
            verdict=verdict,
            result=result,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def get(self, run_id: str) -> RunRow | None:
        return self.session.get(RunRow, run_id)

    def update(
        self,
        row: RunRow,
        *,
        status: str | None = None,
        verdict: str | None = None,
        result: dict[str, Any] | None = None,
    ) -> RunRow:
        if status is not None:
            row.status = status
        if result is not None:
            row.result = result
            row.verdict = verdict
        self.session.flush()
        return row

    def list_for_user(self, user_id: str, limit: int = 50, offset: int = 0) -> list[RunRow]:
        return list(
            self.session.scalars(
                select(RunRow)
                .where(RunRow.user_id == user_id)
                .order_by(RunRow.created_at.desc(), RunRow.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
