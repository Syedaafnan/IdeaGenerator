"""Input validation at the edge. Everything the browser sends is checked here before it goes
deeper. Extra fields are refused so nothing unexpected is passed on."""

from __future__ import annotations

from typing import Annotated, Any

from idea_schemas import Dimension, Goal
from pydantic import BaseModel, ConfigDict, Field, field_validator

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
Short = Annotated[str, Field(min_length=1, max_length=60)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignupIn(Strict):
    email: Annotated[str, Field(pattern=EMAIL_PATTERN, max_length=254)]
    password: Annotated[str, Field(min_length=8, max_length=128)]

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.strip().lower()


class LoginIn(Strict):
    email: Annotated[str, Field(min_length=3, max_length=254)]
    password: Annotated[str, Field(min_length=1, max_length=128)]

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.strip().lower()


class ProfileIn(Strict):
    goal: Goal
    weekly_hours: Annotated[float, Field(gt=0, le=168)]
    weeks_available: Annotated[float, Field(gt=0, le=104)]
    skills: Annotated[list[Short], Field(max_length=30)] = Field(default_factory=list)
    interests: Annotated[list[Short], Field(max_length=30)] = Field(default_factory=list)
    compute: Annotated[str, Field(min_length=1, max_length=30)] = "laptop"


class IdeaDraftIn(Strict):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    description: Annotated[str, Field(min_length=1, max_length=4000)]
    target_user: Annotated[str, Field(min_length=1, max_length=300)]
    core_features: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=300)]], Field(max_length=20)
    ] = Field(default_factory=list)
    estimated_hours: Annotated[float, Field(ge=0, le=5000)] | None = None


class IdeaSaveIn(IdeaDraftIn):
    idea_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")] | None = None


Money = Annotated[float, Field(gt=0, le=100)]


class DiscoverIn(Strict):
    niche_hint: Annotated[str, Field(max_length=200)] | None = None
    max_ideas: Annotated[int, Field(ge=1, le=10)] = 5
    budget_usd: Money | None = None


class ValidateIn(Strict):
    idea: IdeaDraftIn
    idea_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")] | None = None
    budget_usd: Money | None = None
    estimated_cost_usd: Annotated[float, Field(ge=0, le=100)] | None = None


class ApprovalIn(Strict):
    approve: bool


class AnswersIn(Strict):
    answers: Annotated[
        dict[Annotated[str, Field(max_length=100)], Annotated[str, Field(max_length=2000)]],
        Field(min_length=1, max_length=20),
    ]


class RecordIn(Strict):
    """Save a finished validation: the idea and its run. The scores and the verdict are NOT taken
    from the client, the gateway reads them from the orchestrator, so history cannot be forged."""

    idea: IdeaDraftIn
    idea_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")] | None = None


class ChallengeIn(Strict):
    """A challenge re-validates the idea with the student's objection. The critic keeps it only
    if the cited evidence supports it, so the evidence ids of the score are sent along."""

    claim: Annotated[str, Field(min_length=1, max_length=1000)]
    dimension: Dimension
    evidence_ids: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=200)]], Field(max_length=20)
    ] = Field(default_factory=list)
    idea: IdeaDraftIn
    idea_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")] | None = None


class WhatIfIn(Strict):
    change_index: Annotated[int, Field(ge=0, le=50)] = 0
    apply: bool = False


def dump(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json", exclude_none=True)
