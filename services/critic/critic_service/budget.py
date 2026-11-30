"""Budget guard: the system states the cost and waits for approval before going over budget."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Decision = Literal["allow", "needs_approval", "deny"]
HARD_CAP_FACTOR = 3.0


class BudgetRequest(BaseModel):
    spent_usd: float = Field(ge=0)
    estimated_usd: float = Field(ge=0)
    budget_usd: float = Field(gt=0)
    approved: bool = False


class BudgetResult(BaseModel):
    decision: Decision
    projected_usd: float
    budget_usd: float
    over_by_usd: float
    message: str


def check_budget(req: BudgetRequest) -> BudgetResult:
    projected = req.spent_usd + req.estimated_usd
    over = max(0.0, projected - req.budget_usd)
    if over == 0.0:
        return BudgetResult(
            decision="allow",
            projected_usd=projected,
            budget_usd=req.budget_usd,
            over_by_usd=0.0,
            message=f"Within budget: ${projected:.2f} of ${req.budget_usd:.2f}.",
        )
    if projected > req.budget_usd * HARD_CAP_FACTOR:
        return BudgetResult(
            decision="deny",
            projected_usd=projected,
            budget_usd=req.budget_usd,
            over_by_usd=over,
            message=f"Refused: ${projected:.2f} is above the hard cap of "
            f"${req.budget_usd * HARD_CAP_FACTOR:.2f}.",
        )
    if req.approved:
        return BudgetResult(
            decision="allow",
            projected_usd=projected,
            budget_usd=req.budget_usd,
            over_by_usd=over,
            message=f"Approved by the user: ${over:.2f} over the budget of ${req.budget_usd:.2f}.",
        )
    return BudgetResult(
        decision="needs_approval",
        projected_usd=projected,
        budget_usd=req.budget_usd,
        over_by_usd=over,
        message=f"This step would cost about ${req.estimated_usd:.2f} and take the run to "
        f"${projected:.2f}, ${over:.2f} over the ${req.budget_usd:.2f} budget. "
        "Approve to continue.",
    )
