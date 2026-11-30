"""Budgets per run. Spend comes from the traces, so the numbers cannot drift from the record."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from agentops_service.db import Db

State = Literal["ok", "warning", "needs_approval"]
WARN_AT = 0.8


class BudgetSet(BaseModel):
    limit_usd: float = Field(gt=0)


class BudgetStatus(BaseModel):
    run_id: str
    limit_usd: float | None
    approved_extra_usd: float
    effective_limit_usd: float | None
    spent_usd: float
    remaining_usd: float | None
    state: State
    message: str


def set_budget(db: Db, run_id: str, limit_usd: float) -> None:
    with db.tx() as c:
        c.execute(
            "INSERT INTO budgets (run_id, limit_usd) VALUES (?, ?) "
            "ON CONFLICT(run_id) DO UPDATE SET limit_usd = excluded.limit_usd",
            (run_id, limit_usd),
        )


def approve_extra(db: Db, run_id: str, extra_usd: float) -> bool:
    with db.tx() as c:
        cur = c.execute(
            "UPDATE budgets SET approved_extra_usd = approved_extra_usd + ? WHERE run_id = ?",
            (extra_usd, run_id),
        )
        return cur.rowcount == 1


def budget_status(db: Db, run_id: str) -> BudgetStatus:
    spent = db.query(
        "SELECT COALESCE(SUM(cost_usd), 0) AS s FROM traces WHERE run_id = ?", (run_id,)
    )
    spent_usd = round(float(spent[0]["s"]), 6)
    rows = db.query("SELECT limit_usd, approved_extra_usd FROM budgets WHERE run_id = ?", (run_id,))
    if not rows:
        return BudgetStatus(
            run_id=run_id,
            limit_usd=None,
            approved_extra_usd=0.0,
            effective_limit_usd=None,
            spent_usd=spent_usd,
            remaining_usd=None,
            state="ok",
            message="No budget set for this run.",
        )
    limit = float(rows[0]["limit_usd"])
    extra = float(rows[0]["approved_extra_usd"])
    effective = limit + extra
    remaining = round(effective - spent_usd, 6)
    if spent_usd >= effective:
        state: State = "needs_approval"
        message = (
            f"Spent ${spent_usd:.2f} of ${effective:.2f}. Stop and ask the user before going on."
        )
    elif spent_usd >= effective * WARN_AT:
        state = "warning"
        message = f"Spent ${spent_usd:.2f} of ${effective:.2f}, close to the limit."
    else:
        state = "ok"
        message = f"Spent ${spent_usd:.2f} of ${effective:.2f}."
    return BudgetStatus(
        run_id=run_id,
        limit_usd=limit,
        approved_extra_usd=extra,
        effective_limit_usd=effective,
        spent_usd=spent_usd,
        remaining_usd=remaining,
        state=state,
        message=message,
    )
