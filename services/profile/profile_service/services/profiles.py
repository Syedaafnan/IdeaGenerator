from __future__ import annotations

from typing import Any

from idea_schemas.models import Profile
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from profile_service.errors import ConflictError, InvalidInputError, NotFoundError
from profile_service.repositories import ProfileRepository

_SERVER_FIELDS = {"profile_id", "version"}
_RETRIES = 3


class ProfileService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.profiles = ProfileRepository(session)

    def get(self, user_id: str, version: int | None = None) -> Profile:
        row = (
            self.profiles.latest(user_id)
            if version is None
            else self.profiles.get(user_id, version)
        )
        if row is None:
            raise NotFoundError("no profile yet" if version is None else "unknown profile version")
        return Profile(profile_id=user_id, version=row.version, **row.data)

    def update(self, user_id: str, payload: dict[str, Any]) -> Profile:
        """Every edit creates a new version. profile_id and version are set by the server."""
        candidate = {**payload, "profile_id": user_id, "version": 1}
        try:
            validated = Profile.model_validate(candidate)
        except ValidationError as exc:
            raise InvalidInputError(
                exc.errors(include_url=False, include_context=False, include_input=False)
            ) from exc
        data = validated.model_dump(mode="json", exclude=_SERVER_FIELDS)
        for _ in range(_RETRIES):
            try:
                row = self.profiles.add_next_version(user_id, data)
                self.session.commit()
            except IntegrityError:
                self.session.rollback()  # another writer took the version number, try again
                continue
            return Profile(profile_id=user_id, version=row.version, **data)
        raise ConflictError("profile was changed by another request, try again")
