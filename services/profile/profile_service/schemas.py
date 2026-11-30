"""API request and response models. Shared contracts come from idea_schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from idea_schemas.models import (
    Dimension,
    DimensionScore,
    Idea,
    Verdict,
    VerdictResult,
)
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Ids and versions end up inside cache keys, so they must not contain ":" or spaces.
ID_PATTERN = r"^[A-Za-z0-9._-]{1,64}$"
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

IdStr = Annotated[str, Field(pattern=ID_PATTERN)]
RunMode = Literal["discover", "validate"]
RunStatus = Literal["pending", "running", "completed", "failed"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignupRequest(Strict):
    email: Annotated[str, Field(pattern=EMAIL_PATTERN, max_length=254)]
    password: Annotated[str, Field(min_length=8, max_length=128)]

    @field_validator("email")
    @classmethod
    def _normalise(cls, value: str) -> str:
        return value.strip().lower()


class LoginRequest(Strict):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def _normalise(cls, value: str) -> str:
        return value.strip().lower()


class UserOut(Strict):
    user_id: str
    email: str


class TokenResponse(Strict):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


class IdeaIn(Strict):
    """Posting an existing idea_id adds a new version of that idea."""

    idea_id: IdStr | None = None
    title: Annotated[str, Field(min_length=1)]
    description: Annotated[str, Field(min_length=1)]
    target_user: Annotated[str, Field(min_length=1)]
    core_features: list[str] = Field(default_factory=list)
    estimated_hours: float | None = Field(default=None, ge=0)
    scores: list[DimensionScore] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_score_per_dimension(self) -> IdeaIn:
        dims = [s.dimension for s in self.scores]
        if len(dims) != len(set(dims)):
            raise ValueError("at most one score per dimension")
        return self


class IdeaOut(Strict):
    idea_id: str
    version: int
    idea: Idea
    scores: list[DimensionScore]
    created_at: datetime


class RunIn(Strict):
    mode: RunMode
    idea_id: IdStr | None = None
    rubric_version: IdStr
    status: RunStatus | None = None
    result: VerdictResult | None = None

    @model_validator(mode="after")
    def _validate_needs_idea(self) -> RunIn:
        if self.mode == "validate" and self.idea_id is None:
            raise ValueError("validate runs need an idea_id")
        return self


class RunPatch(Strict):
    status: RunStatus | None = None
    result: VerdictResult | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> RunPatch:
        if self.status is None and self.result is None:
            raise ValueError("give a status or a result")
        return self


class RunOut(Strict):
    run_id: str
    mode: RunMode
    idea_id: str | None
    idea_version: int | None
    profile_version: int
    rubric_version: str
    status: RunStatus
    verdict: Verdict | None
    result: VerdictResult | None
    created_at: datetime
    updated_at: datetime


class HistoryItem(Strict):
    run_id: str
    mode: RunMode
    idea_id: str | None
    idea_title: str | None
    profile_version: int
    rubric_version: str
    status: RunStatus
    verdict: Verdict | None
    score: float | None
    created_at: datetime


class DimensionCell(Strict):
    score: float | None
    confidence: float
    evidence_ids: list[str]
    abstained: bool


class CompareRow(Strict):
    dimension: Dimension
    a: DimensionCell | None
    b: DimensionCell | None
    delta: float | None = Field(description="a score minus b score, null if either is missing")


class CompareSide(Strict):
    idea_id: str
    version: int
    title: str


class CompareOut(Strict):
    a: CompareSide
    b: CompareSide
    dimensions: list[CompareRow]


class CacheVerdictPut(Strict):
    idea_id: IdStr
    profile_version: Annotated[int, Field(ge=1)]
    rubric_version: IdStr
    verdict: VerdictResult
    ttl_seconds: Annotated[int, Field(gt=0)] | None = None


class CacheStats(Strict):
    backend: str
    hits: int
    misses: int
    sets: int
    hit_ratio: float
