"""The run state machine: explicit states, allowed transitions and a step log for every decision."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field


class State(StrEnum):
    CREATED = "created"
    CHECKING_INPUT = "checking_input"
    CHECKING_CACHE = "checking_cache"
    CHECKING_BUDGET = "checking_budget"
    AWAITING_APPROVAL = "awaiting_approval"
    GENERATING = "generating"
    VALIDATING = "validating"
    DECIDING = "deciding"
    SAVING = "saving"
    DONE = "done"
    BLOCKED = "blocked"
    FAILED = "failed"


TERMINAL = {State.DONE, State.BLOCKED, State.FAILED}

# Allowed moves. Anything else is a bug and raises, so a workflow cannot skip a check.
TRANSITIONS: dict[State, set[State]] = {
    State.CREATED: {State.CHECKING_INPUT},
    State.CHECKING_INPUT: {State.CHECKING_CACHE, State.GENERATING, State.BLOCKED, State.FAILED},
    State.CHECKING_CACHE: {State.CHECKING_BUDGET, State.DONE, State.FAILED},
    State.CHECKING_BUDGET: {State.VALIDATING, State.AWAITING_APPROVAL, State.FAILED},
    State.AWAITING_APPROVAL: {State.CHECKING_BUDGET, State.FAILED},
    State.GENERATING: {State.VALIDATING, State.FAILED},
    State.VALIDATING: {State.DECIDING, State.DONE, State.FAILED},
    State.DECIDING: {State.SAVING, State.FAILED},
    State.SAVING: {State.DONE, State.FAILED},
    State.DONE: set(),
    State.BLOCKED: set(),
    State.FAILED: set(),
}

StepStatus = Literal["ok", "cached", "skipped", "failed", "waiting"]


class StepRecord(BaseModel):
    name: str
    state: State
    status: StepStatus
    started_at: datetime
    latency_ms: int
    attempts: int = 1
    detail: str = ""


class Run(BaseModel):
    run_id: str
    kind: Literal["validate", "discover"]
    state: State = State.CREATED
    steps: list[StepRecord] = Field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def move(self, new: State) -> None:
        if new not in TRANSITIONS[self.state]:
            raise RuntimeError(f"illegal transition {self.state.value} -> {new.value}")
        self.state = new


class StepError(RuntimeError):
    """A step failed after its retries."""


class Caller:
    """HTTP calls with a timeout and retries. Every attempt is counted for the step log."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        retries: int = 2,
        backoff: float = 0.5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self.retries = retries
        self.backoff = backoff
        self._sleep = sleep

    async def call(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        timeout: float = 30.0,
        accept: tuple[int, ...] = (200,),
        retries: int | None = None,
    ) -> tuple[int, Any, int]:
        """Returns (status, body, attempts). Raises StepError when it never works."""
        tries = (self.retries if retries is None else retries) + 1
        last = "no attempt"
        for attempt in range(1, tries + 1):
            try:
                resp = await self._client.request(
                    method, url, json=json, params=params, timeout=timeout
                )
            except httpx.HTTPError as exc:
                last = type(exc).__name__
            else:
                if resp.status_code in accept:
                    body = resp.json() if resp.content else None
                    return resp.status_code, body, attempt
                last = f"HTTP {resp.status_code}"
                if resp.status_code < 500 and resp.status_code != 429:
                    break  # client errors do not improve on retry
            if attempt < tries:
                await self._sleep(self.backoff * 2 ** (attempt - 1))
        raise StepError(f"{method} {url}: {last}")


class Timer:
    def __init__(self) -> None:
        self.started_at = datetime.now(UTC)
        self._t = time.monotonic()

    @property
    def ms(self) -> int:
        return int((time.monotonic() - self._t) * 1000)
