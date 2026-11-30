"""FastAPI app of the Critic and Guardrails (M12)."""

from __future__ import annotations

from fastapi import FastAPI
from idea_schemas import Evidence, Objection
from pydantic import BaseModel, Field

from critic_service.budget import BudgetRequest, BudgetResult, check_budget
from critic_service.claims import Claim, ClaimResult, ObjectionIn, check_claim, check_objection
from critic_service.rails import RailResult, input_rail, screen_evidence


class ClaimsRequest(BaseModel):
    claims: list[Claim] = Field(min_length=1, max_length=100)
    evidence: list[Evidence]


class ClaimsResponse(BaseModel):
    results: list[ClaimResult]
    unsupported: list[str]


class ChallengeRequest(BaseModel):
    objections: list[ObjectionIn] = Field(min_length=1, max_length=50)
    evidence: list[Evidence]


class ChallengeResponse(BaseModel):
    objections: list[Objection]
    accepted: int
    discarded: int


class TextRequest(BaseModel):
    text: str = Field(max_length=200_000)


def create_app() -> FastAPI:
    app = FastAPI(title="M12 Critic and Guardrails")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        return {"status": "ready"}

    @app.post("/claims/check")
    def claims(body: ClaimsRequest) -> ClaimsResponse:
        by_id = {e.evidence_id: e for e in body.evidence}
        results = [check_claim(c, by_id) for c in body.claims]
        return ClaimsResponse(
            results=results,
            unsupported=[r.claim_id for r in results if r.status != "supported"],
        )

    @app.post("/challenge")
    def challenge(body: ChallengeRequest) -> ChallengeResponse:
        by_id = {e.evidence_id: e for e in body.evidence}
        checked = [check_objection(o, by_id) for o in body.objections]
        accepted = sum(1 for o in checked if o.accepted)
        return ChallengeResponse(
            objections=checked, accepted=accepted, discarded=len(checked) - accepted
        )

    @app.post("/guard/input")
    def guard_input(body: TextRequest) -> RailResult:
        return input_rail(body.text)

    @app.post("/guard/evidence")
    def guard_evidence(body: TextRequest) -> RailResult:
        return screen_evidence(body.text)

    @app.post("/budget/check")
    def budget(body: BudgetRequest) -> BudgetResult:
        return check_budget(body)

    return app
