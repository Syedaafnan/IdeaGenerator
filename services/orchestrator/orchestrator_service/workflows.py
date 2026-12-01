"""Validate and Discover as state machines. Every step is traced and every failure is handled."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from idea_schemas import RUBRIC_VERSION, Dimension, Idea, Profile
from pydantic import BaseModel, Field

from orchestrator_service.machine import (
    Caller,
    Run,
    State,
    StepError,
    StepRecord,
    StepStatus,
    Timer,
)

RANK = {"GO": 0, "PIVOT": 1, "INSUFFICIENT EVIDENCE": 2, "NO-GO": 3}


def cache_rubric_version(idea: Idea) -> str:
    """Cache key part: rubric version plus a digest of the idea text, so an edited idea under
    the same id (or a new rubric version) never serves a stale verdict."""
    text = "|".join(
        [
            idea.title,
            idea.description,
            idea.target_user,
            ",".join(idea.core_features),
            str(idea.estimated_hours),
        ]
    )
    digest = hashlib.sha1(text.encode()).hexdigest()[:10]
    return f"{RUBRIC_VERSION}-{digest}"


@dataclass(frozen=True)
class Urls:
    critic: str = "http://critic:8000"
    validators: str = "http://validators:8000"
    verdict: str = "http://verdict:8000"
    profile: str = "http://profile:8000"
    agentops: str | None = None
    ideation: str = "http://ideation:8000"


class ObjectionIn(BaseModel):
    dimension: Dimension
    text: str = Field(min_length=1, max_length=1000)
    evidence_ids: list[str] = Field(default_factory=list)


class ValidateIn(BaseModel):
    idea: Idea
    profile: Profile
    budget_usd: float | None = Field(default=None, gt=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0)
    objections: list[ObjectionIn] = Field(default_factory=list)  # the Challenge button


class DiscoverIn(BaseModel):
    profile: Profile
    niche: str | None = None
    count: int = Field(default=5, ge=1, le=10)
    budget_usd: float | None = Field(default=None, gt=0)


def profile_text(profile: Profile) -> str:
    """Free text of a profile that reaches the scorer prompt. It must pass the input rail too."""
    return " ".join([*profile.skills, *profile.interests, profile.compute])


def idea_text(idea: Idea) -> str:
    return " ".join([idea.title, idea.description, idea.target_user, *idea.core_features])


class Orchestrator:
    def __init__(self, caller: Caller, urls: Urls, concurrency: int = 2) -> None:
        self.caller = caller
        self.urls = urls
        self.runs: dict[str, Run] = {}
        self.requests: dict[str, ValidateIn] = {}
        self._gate = asyncio.Semaphore(concurrency)

    # bookkeeping

    def new_run(self, kind: Literal["validate", "discover"], run_id: str | None = None) -> Run:
        run = Run(run_id=run_id or f"run-{uuid.uuid4().hex[:10]}", kind=kind)
        self.runs[run.run_id] = run
        return run

    async def record(
        self,
        run: Run,
        name: str,
        status: StepStatus,
        timer: Timer,
        attempts: int = 1,
        detail: str = "",
    ) -> None:
        run.steps.append(
            StepRecord(
                name=name,
                state=run.state,
                status=status,
                started_at=timer.started_at,
                latency_ms=timer.ms,
                attempts=attempts,
                detail=detail[:300],
            )
        )
        if self.urls.agentops:  # best effort, a lost trace never breaks a run
            body = {
                "run_id": run.run_id,
                "step_id": f"{name}-{len(run.steps)}",
                "agent": "orchestrator",
                "kind": "workflow_step",
                "input_hash": hashlib.sha256(name.encode()).hexdigest(),
                "output_summary": f"{status}: {detail}"[:300],
                "latency_ms": timer.ms,
                "error": detail if status == "failed" else None,
                "started_at": timer.started_at.isoformat(),
            }
            with contextlib.suppress(StepError):
                await self.caller.call(
                    "POST", f"{self.urls.agentops}/traces", json=body, timeout=5.0, retries=0
                )

    def fail(self, run: Run, message: str) -> Run:
        run.error = message
        run.move(State.FAILED)
        return run

    # Validate

    def crash(self, run: Run, exc: Exception) -> Run:
        """Any unexpected error ends the run as FAILED, so a run never stays stuck."""
        run.error = f"unexpected error: {type(exc).__name__}: {exc}"
        run.state = State.FAILED
        return run

    async def validate(self, req: ValidateIn, run: Run | None = None, resume: bool = False) -> Run:
        run = run or self.new_run("validate")
        try:
            return await self._validate(req, run, resume)
        except Exception as exc:
            return self.crash(run, exc)

    async def _validate(self, req: ValidateIn, run: Run, resume: bool = False) -> Run:
        self.requests[run.run_id] = req
        approved = resume
        if not resume:
            run.move(State.CHECKING_INPUT)
            blocked = await self._check_input(run, req)
            if blocked is not None:
                return blocked
            cached = await self._check_cache(run, req)
            if cached is not None:
                return cached
        budget = await self._check_budget(run, req, approved)
        if budget is not None:
            return budget
        return await self._validate_and_decide(run, req)

    async def _check_input(self, run: Run, req: ValidateIn) -> Run | None:
        timer = Timer()
        try:
            _, body, attempts = await self.caller.call(
                "POST",
                f"{self.urls.critic}/guard/input",
                json={"text": idea_text(req.idea) + " " + profile_text(req.profile)},
                retries=1,
            )
        except StepError as exc:  # the rail fails closed: no check, no run
            await self.record(run, "input_rail", "failed", timer, detail=str(exc))
            return self.fail(run, f"input rail unavailable: {exc}")
        if body["decision"] == "block":
            await self.record(run, "input_rail", "failed", timer, attempts, body["reason"])
            run.result = {"blocked": True, "reason": body["reason"], "findings": body["findings"]}
            run.move(State.BLOCKED)
            return run
        await self.record(run, "input_rail", "ok", timer, attempts, body["reason"])
        run.move(State.CHECKING_CACHE)
        return None

    async def _check_cache(self, run: Run, req: ValidateIn) -> Run | None:
        timer = Timer()
        params = {
            "idea_id": req.idea.idea_id,
            "profile_version": req.profile.version,
            "rubric_version": cache_rubric_version(req.idea),
        }
        if req.objections:  # a challenge changes the inputs, so the cached verdict does not apply
            await self.record(run, "cache_lookup", "skipped", timer, detail="challenge run")
            return None
        try:
            status, body, attempts = await self.caller.call(
                "GET",
                f"{self.urls.profile}/cache/verdict",
                params=params,
                accept=(200, 404),
                retries=1,
            )
        except StepError as exc:  # the cache is optional
            await self.record(run, "cache_lookup", "skipped", timer, detail=f"cache down: {exc}")
            return None
        if status == 200:
            await self.record(run, "cache_lookup", "cached", timer, attempts, "cache hit")
            run.result = {"verdict": body, "from_cache": True}
            run.move(State.DONE)
            return run
        await self.record(run, "cache_lookup", "ok", timer, attempts, "cache miss")
        return None

    async def _check_budget(self, run: Run, req: ValidateIn, approved: bool) -> Run | None:
        if run.state == State.AWAITING_APPROVAL or run.state == State.CHECKING_CACHE:
            run.move(State.CHECKING_BUDGET)
        timer = Timer()
        if req.budget_usd is None:
            await self.record(run, "budget", "skipped", timer, detail="no budget set")
            run.move(State.VALIDATING)
            return None
        spent = 0.0
        if self.urls.agentops:
            try:
                await self.caller.call(
                    "PUT",
                    f"{self.urls.agentops}/runs/{run.run_id}/budget",
                    json={"limit_usd": req.budget_usd},
                    retries=0,
                )
                _, status_body, _ = await self.caller.call(
                    "GET", f"{self.urls.agentops}/runs/{run.run_id}/budget", retries=0
                )
                spent = float(status_body["spent_usd"])
            except StepError:
                pass  # no spend record yet: treat as zero
        try:
            _, body, attempts = await self.caller.call(
                "POST",
                f"{self.urls.critic}/budget/check",
                json={
                    "spent_usd": spent,
                    "estimated_usd": req.estimated_cost_usd,
                    "budget_usd": req.budget_usd,
                    "approved": approved,
                },
                retries=1,
            )
        except StepError as exc:
            await self.record(run, "budget", "failed", timer, detail=str(exc))
            return self.fail(run, f"budget guard unavailable: {exc}")
        if body["decision"] == "needs_approval":
            await self.record(run, "budget", "waiting", timer, attempts, body["message"])
            run.result = {"needs_approval": True, "message": body["message"]}
            run.move(State.AWAITING_APPROVAL)
            return run
        if body["decision"] == "deny":
            await self.record(run, "budget", "failed", timer, attempts, body["message"])
            return self.fail(run, body["message"])
        await self.record(run, "budget", "ok", timer, attempts, body["message"])
        run.move(State.VALIDATING)
        return None

    async def _validate_and_decide(self, run: Run, req: ValidateIn) -> Run:
        timer = Timer()
        try:
            _, bundle, attempts = await self.caller.call(
                "POST",
                f"{self.urls.validators}/validate",
                json={
                    "idea": req.idea.model_dump(mode="json"),
                    "profile": req.profile.model_dump(mode="json"),
                    "run_id": run.run_id,
                },
                timeout=600.0,
                retries=0,  # not idempotent: a retry would run (and pay for) the validation twice
            )
        except StepError as exc:
            await self.record(run, "validators", "failed", timer, detail=str(exc))
            return self.fail(run, f"validation agents failed: {exc}")
        await self.record(
            run, "validators", "ok", timer, attempts, f"{len(bundle['scores'])} scores"
        )
        run.move(State.DECIDING)

        try:
            await self._guard_bundle(run, bundle)
        except StepError as exc:  # fetched text is data: unscreened means stop (fail closed)
            return self.fail(run, f"evidence guard unavailable: {exc}")
        unsupported = await self._check_claims(run, bundle)

        objections: list[dict[str, Any]] = []
        if req.objections:
            timer = Timer()
            try:
                _, checked, attempts = await self.caller.call(
                    "POST",
                    f"{self.urls.critic}/challenge",
                    json={
                        "objections": [o.model_dump(mode="json") for o in req.objections],
                        "evidence": bundle["evidence"],
                    },
                    retries=1,
                )
                objections = checked["objections"]
                await self.record(
                    run,
                    "challenge",
                    "ok",
                    timer,
                    attempts,
                    f"{checked['accepted']} accepted, {checked['discarded']} discarded",
                )
            except StepError as exc:
                await self.record(run, "challenge", "failed", timer, detail=str(exc))
                return self.fail(run, f"critic unavailable for the challenge: {exc}")

        timer = Timer()
        try:
            _, verdict, attempts = await self.caller.call(
                "POST",
                f"{self.urls.verdict}/verdict",
                json={
                    "idea": req.idea.model_dump(mode="json"),
                    "profile": req.profile.model_dump(mode="json"),
                    "scores": bundle["scores"],
                    "gate_facts": bundle["gate_facts"],
                    "objections": objections,
                },
                retries=1,
            )
        except StepError as exc:
            await self.record(run, "verdict", "failed", timer, detail=str(exc))
            return self.fail(run, f"verdict engine failed: {exc}")
        await self.record(run, "verdict", "ok", timer, attempts, str(verdict["verdict"]))
        run.move(State.SAVING)

        timer = Timer()
        try:
            await self.caller.call(
                "PUT",
                f"{self.urls.profile}/cache/verdict",
                json={
                    "idea_id": req.idea.idea_id,
                    "profile_version": req.profile.version,
                    "rubric_version": cache_rubric_version(req.idea),
                    "verdict": {**verdict, "rubric_version": cache_rubric_version(req.idea)},
                },
                retries=1,
            )
            await self.record(run, "cache_store", "ok", timer, detail="stored")
        except StepError as exc:  # losing the cache write is not worth failing the run
            await self.record(run, "cache_store", "skipped", timer, detail=f"not stored: {exc}")
        run.result = {
            "verdict": verdict,
            "scores": bundle["scores"],
            "gate_facts": bundle["gate_facts"],
            "evidence": bundle["evidence"],
            "agents": bundle["agents"],
            "unsupported_claims": unsupported,
            "from_cache": False,
        }
        run.move(State.DONE)
        return run

    async def _guard_bundle(self, run: Run, bundle: dict[str, Any]) -> None:
        """Second injection layer (M12): screen every evidence snippet before scoring is used.

        Blocked evidence is dropped. A score left with no evidence abstains.
        """
        timer = Timer()
        evidence: list[dict[str, Any]] = bundle.get("evidence", [])
        try:
            results = await asyncio.gather(
                *(
                    self.caller.call(
                        "POST",
                        f"{self.urls.critic}/guard/evidence",
                        json={"text": str(e.get("snippet", ""))},
                        retries=1,
                    )
                    for e in evidence
                )
            )
        except StepError as exc:
            await self.record(run, "evidence_guard", "failed", timer, detail=str(exc))
            raise
        blocked = {
            str(e.get("evidence_id"))
            for e, (_, body, _) in zip(evidence, results, strict=True)
            if body.get("decision") == "block"
        }
        if blocked:
            bundle["evidence"] = [e for e in evidence if str(e.get("evidence_id")) not in blocked]
            for score in bundle["scores"]:
                ids = score.get("evidence_ids") or []
                kept = [i for i in ids if i not in blocked]
                if len(kept) == len(ids):
                    continue
                score["evidence_ids"] = kept
                if not kept and not score.get("abstained"):
                    score.update(
                        abstained=True,
                        score=None,
                        confidence=0.0,
                        rationale="all cited evidence was blocked by the evidence guard",
                    )
        await self.record(
            run,
            "evidence_guard",
            "ok",
            timer,
            detail=f"{len(evidence)} screened, {len(blocked)} blocked",
        )

    async def _check_claims(self, run: Run, bundle: dict[str, Any]) -> list[str]:
        """Claim check (M12): does each scorer rationale follow from its cited evidence?

        Result is recorded and returned for the UI. It does not change a score.
        """
        timer = Timer()
        claims = [
            {
                "claim_id": str(sc.get("dimension")),
                "text": str(sc["rationale"]),
                "evidence_ids": sc.get("evidence_ids") or [],
            }
            for sc in bundle["scores"]
            if sc.get("rationale") and not sc.get("abstained")
        ]
        if not claims:
            await self.record(run, "claim_check", "skipped", timer, detail="no claims")
            return []
        try:
            _, body, attempts = await self.caller.call(
                "POST",
                f"{self.urls.critic}/claims/check",
                json={"claims": claims, "evidence": bundle["evidence"]},
                retries=1,
            )
        except StepError as exc:
            await self.record(run, "claim_check", "failed", timer, detail=str(exc))
            return []
        unsupported = [str(c) for c in body.get("unsupported", [])]
        await self.record(
            run,
            "claim_check",
            "ok",
            timer,
            attempts,
            f"{len(claims)} checked, {len(unsupported)} unsupported",
        )
        return unsupported

    async def approve(self, run_id: str, extra_usd: float) -> Run:
        """Approve and run the rest of the validation before returning (used by tests)."""
        req = await self.prepare_approval(run_id, extra_usd)
        return await self.validate(req, self.runs[run_id], resume=True)

    async def prepare_approval(self, run_id: str, extra_usd: float) -> ValidateIn:
        """Check the run is waiting and record the approval. Fast, so the HTTP call can return
        at once while the validation continues in the background."""
        run = self.runs[run_id]
        req = self.requests[run_id]
        if run.state != State.AWAITING_APPROVAL:
            raise ValueError("this run is not waiting for approval")
        if self.urls.agentops:
            await self.caller.call(
                "POST",
                f"{self.urls.agentops}/runs/{run_id}/budget/approve",
                json={"extra_usd": extra_usd},
                retries=0,
                accept=(200, 404),
            )
        run.result = None
        return req

    # Discover

    async def discover(self, req: DiscoverIn, run: Run | None = None) -> Run:
        run = run or self.new_run("discover")
        try:
            return await self._discover(req, run)
        except Exception as exc:
            return self.crash(run, exc)

    async def _discover(self, req: DiscoverIn, run: Run) -> Run:
        run.move(State.CHECKING_INPUT)
        timer = Timer()
        if req.niche:
            try:
                _, body, attempts = await self.caller.call(
                    "POST", f"{self.urls.critic}/guard/input", json={"text": req.niche}, retries=1
                )
            except StepError as exc:
                await self.record(run, "input_rail", "failed", timer, detail=str(exc))
                return self.fail(run, f"input rail unavailable: {exc}")
            if body["decision"] == "block":
                await self.record(run, "input_rail", "failed", timer, attempts, body["reason"])
                run.result = {"blocked": True, "reason": body["reason"]}
                run.move(State.BLOCKED)
                return run
            await self.record(run, "input_rail", "ok", timer, attempts, body["reason"])
        else:
            await self.record(run, "input_rail", "skipped", timer, detail="no free text")
        run.move(State.GENERATING)

        timer = Timer()
        try:
            _, generated, attempts = await self.caller.call(
                "POST",
                f"{self.urls.ideation}/discover",
                json={
                    "profile": req.profile.model_dump(mode="json"),
                    "niche": req.niche,
                    "count": req.count,
                },
                timeout=900.0,
                retries=1,
            )
            ideas = [Idea.model_validate(i) for i in generated["ideas"]]
        except (StepError, KeyError, ValueError) as exc:
            await self.record(run, "ideation", "failed", timer, detail=str(exc))
            return self.fail(run, f"idea generator failed: {exc}")
        await self.record(run, "ideation", "ok", timer, attempts, f"{len(ideas)} ideas")
        run.move(State.VALIDATING)

        # R16: the budget of the Discover run is split, so N ideas cannot spend N times the limit
        share = None if req.budget_usd is None else req.budget_usd / max(1, len(ideas))

        async def check(n: int, idea: Idea) -> dict[str, Any]:
            async with self._gate:  # the local model serves a few scores at a time
                child = self.new_run("validate", f"{run.run_id}.{n}")
                await self.validate(
                    ValidateIn(idea=idea, profile=req.profile, budget_usd=share), child
                )
            verdict = (child.result or {}).get("verdict") if child.state == State.DONE else None
            return {
                "idea": idea.model_dump(mode="json"),
                "run_id": child.run_id,
                "state": child.state.value,
                "verdict": verdict,
                "error": child.error,
            }

        timer = Timer()
        outcomes = await asyncio.gather(*(check(n, i) for n, i in enumerate(ideas, start=1)))
        ranked = sorted(
            outcomes,
            key=lambda o: (
                RANK.get(str((o["verdict"] or {}).get("verdict")), 9),
                -float((o["verdict"] or {}).get("score") or 0.0),
            ),
        )
        await self.record(run, "validate_all", "ok", timer, detail=f"{len(ranked)} ideas checked")
        run.result = {"ranked": ranked}
        run.move(State.DONE)  # discover ends after ranking
        return run
