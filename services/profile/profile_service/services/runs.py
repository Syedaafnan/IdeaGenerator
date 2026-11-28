from __future__ import annotations

from typing import Any, cast

from idea_schemas.models import VerdictResult
from sqlalchemy.orm import Session

from profile_service.errors import ConflictError, NotFoundError
from profile_service.models import RunRow
from profile_service.repositories import (
    IdeaRepository,
    ProfileRepository,
    RunRepository,
)
from profile_service.schemas import HistoryItem, RunIn, RunOut, RunPatch


def _result_json(result: VerdictResult | None) -> dict[str, Any] | None:
    return result.model_dump(mode="json") if result is not None else None


def to_run_out(row: RunRow) -> RunOut:
    return RunOut.model_validate(
        {
            "run_id": row.id,
            "mode": row.mode,
            "idea_id": row.idea_id,
            "idea_version": row.idea_version,
            "profile_version": row.profile_version,
            "rubric_version": row.rubric_version,
            "status": row.status,
            "verdict": row.verdict,
            "result": row.result,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
    )


class RunService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.runs = RunRepository(session)
        self.profiles = ProfileRepository(session)
        self.ideas = IdeaRepository(session)

    def create(self, user_id: str, body: RunIn) -> RunOut:
        """Record a run against the current profile version and idea version."""
        profile = self.profiles.latest(user_id)
        if profile is None:
            raise ConflictError("set a profile before starting a run")
        idea_version: int | None = None
        if body.idea_id is not None:
            idea = self.ideas.get(body.idea_id)
            latest = self.ideas.latest_version(body.idea_id)
            if idea is None or idea.user_id != user_id or latest is None:
                raise NotFoundError("idea not found")
            idea_version = latest.version
        status = body.status or ("completed" if body.result else "pending")
        row = self.runs.add(
            user_id=user_id,
            mode=body.mode,
            idea_id=body.idea_id,
            idea_version=idea_version,
            profile_version=profile.version,
            rubric_version=body.rubric_version,
            status=status,
            verdict=body.result.verdict.value if body.result else None,
            result=_result_json(body.result),
        )
        self.session.commit()
        return to_run_out(row)

    def get(self, user_id: str, run_id: str) -> RunOut:
        return to_run_out(self._owned(user_id, run_id))

    def patch(self, user_id: str, run_id: str, body: RunPatch) -> RunOut:
        row = self._owned(user_id, run_id)
        self.runs.update(
            row,
            status=body.status,
            verdict=body.result.verdict.value if body.result else None,
            result=_result_json(body.result),
        )
        self.session.commit()
        return to_run_out(row)

    def history(self, user_id: str, limit: int = 50, offset: int = 0) -> list[HistoryItem]:
        items = []
        for row in self.runs.list_for_user(user_id, limit, offset):
            title = None
            if row.idea_id is not None and row.idea_version is not None:
                version = self.ideas.get_version(row.idea_id, row.idea_version)
                title = cast("str | None", version.data.get("title")) if version else None
            score = row.result.get("score") if row.result else None
            items.append(
                HistoryItem.model_validate(
                    {
                        "run_id": row.id,
                        "mode": row.mode,
                        "idea_id": row.idea_id,
                        "idea_title": title,
                        "profile_version": row.profile_version,
                        "rubric_version": row.rubric_version,
                        "status": row.status,
                        "verdict": row.verdict,
                        "score": score,
                        "created_at": row.created_at,
                    }
                )
            )
        return items

    def _owned(self, user_id: str, run_id: str) -> RunRow:
        row = self.runs.get(run_id)
        if row is None or row.user_id != user_id:
            raise NotFoundError("run not found")
        return row
