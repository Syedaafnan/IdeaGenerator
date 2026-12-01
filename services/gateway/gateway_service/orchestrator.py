"""How the gateway starts and follows runs.

The orchestrator (M3) owns run state. The gateway forwards, checks who owns a run, and turns
the run's step log into server sent events for the browser.

M3 API used by HttpOrchestrator (it has no user concept, so the gateway adds one):

    POST /runs/discover  {"profile", "niche"?, "count"}            -> 202 {"run_id", "state"}
    POST /runs/validate  {"idea", "profile", "objections"?, ...}   -> 202 {"run_id", "state"}
    GET  /runs/{id}      -> {"run_id", "kind", "state", "steps": [...], "result", "error"}
    POST /runs/{id}/approve {"extra_usd": n}

M3 has no push channel, so progress is made by polling GET /runs/{id} and sending every new
step as an event. A challenge is a new Validate run with objections.

Ownership: the run id the browser sees is "<m3 run id>-<tag>", where tag is an HMAC of the user
id and the run id. Any gateway replica can check it, so no run table is kept in the gateway.

Until M3 exists, DirectDiscover runs the Discover workflow by calling M8 straight away. It keeps
run state in this pod's memory (not safe with several replicas) and the events are replayed from
M8's trace after the call returns. Validate needs M3.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any, Protocol

import httpx

from gateway_service.upstream import Upstream, UpstreamError

TERMINAL = {"done", "error"}
M3_TERMINAL = {"done", "failed", "blocked"}
KEEPALIVE_SECONDS = 15.0
MAX_RUNS = 200


class NotSupportedError(Exception):
    """The current mode cannot do this (for example Validate without the orchestrator)."""


class RunNotFoundError(Exception):
    pass


class Orchestrator(Protocol):
    def start(
        self, kind: str, user_id: str, token: str, profile: dict[str, Any], payload: dict[str, Any]
    ) -> dict[str, Any]: ...

    def get(self, run_id: str, user_id: str) -> dict[str, Any]: ...

    def events(self, run_id: str, user_id: str) -> Iterator[dict[str, Any] | None]: ...

    def action(
        self, run_id: str, user_id: str, name: str, body: dict[str, Any]
    ) -> dict[str, Any]: ...


def status_of(state: str) -> str:
    return {
        "done": "done",
        "failed": "failed",
        "blocked": "blocked",
        "awaiting_approval": "waiting_approval",
    }.get(state, "running")


class HttpOrchestrator:
    def __init__(
        self,
        base_url: str,
        secret: str,
        timeout: float = 20.0,
        poll_seconds: float = 0.7,
        approval_extra_usd: float = 1.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        root = base_url.rstrip("/")
        self.up = Upstream(
            "orchestrator",
            root,
            timeout,
            client=httpx.Client(base_url=root, timeout=timeout, transport=transport),
        )
        self._secret = secret.encode()
        self.poll_seconds = poll_seconds
        self.approval_extra_usd = approval_extra_usd
        self._sleep = sleep
        self._clock = clock

    # ----- run ids -----

    def _tag(self, user_id: str, run_id: str) -> str:
        mac = hmac.new(self._secret, f"{user_id}:{run_id}".encode(), hashlib.sha256)
        return mac.hexdigest()[:12]

    def public_id(self, user_id: str, run_id: str) -> str:
        return f"{run_id}-{self._tag(user_id, run_id)}"

    def resolve(self, public_id: str, user_id: str) -> str:
        run_id, _, tag = public_id.rpartition("-")
        if not run_id or not hmac.compare_digest(tag, self._tag(user_id, run_id)):
            raise RunNotFoundError()
        return run_id

    # ----- calls -----

    def _check(self, status: int, body: Any) -> dict[str, Any]:
        if status == 404:
            raise RunNotFoundError()
        if status >= 400:
            detail = body.get("detail") if isinstance(body, dict) else None
            raise UpstreamError("orchestrator", status, json.dumps(detail or body)[:300])
        return dict(body or {})

    def start(
        self, kind: str, user_id: str, token: str, profile: dict[str, Any], payload: dict[str, Any]
    ) -> dict[str, Any]:
        if kind == "discover":
            body: dict[str, Any] = {
                "profile": profile,
                "count": min(int(payload.get("max_ideas", 5)), 10),
            }
            if payload.get("niche_hint"):
                body["niche"] = payload["niche_hint"]
            if payload.get("budget_usd"):
                body["budget_usd"] = payload["budget_usd"]
        else:
            idea_id = payload.get("idea_id") or f"idea-{uuid.uuid4().hex[:10]}"
            body = {"idea": {**payload["idea"], "idea_id": idea_id}, "profile": profile}
            for key in ("budget_usd", "estimated_cost_usd", "objections"):
                if payload.get(key):
                    body[key] = payload[key]
        status, data = self.up.request("POST", f"/runs/{kind}", json=body)
        run = self._check(status, data)
        return {
            "run_id": self.public_id(user_id, run["run_id"]),
            "status": status_of(str(run.get("state", ""))),
            "state": run.get("state"),
        }

    def _run(self, public_id: str, user_id: str) -> dict[str, Any]:
        run_id = self.resolve(public_id, user_id)
        status, body = self.up.request("GET", f"/runs/{run_id}")
        return self._check(status, body)

    def get(self, run_id: str, user_id: str) -> dict[str, Any]:
        run = self._run(run_id, user_id)
        state = str(run.get("state", ""))
        return {
            "run_id": run_id,
            "kind": run.get("kind"),
            "status": status_of(state),
            "state": state,
            "steps": run.get("steps", []),
            "result": run.get("result"),
            "error": run.get("error"),
        }

    def events(self, run_id: str, user_id: str) -> Iterator[dict[str, Any] | None]:
        seen = 0
        seq = 0
        waiting_announced = False
        last_emit = self._clock()
        while True:
            run = self._run(run_id, user_id)
            out: list[dict[str, Any]] = []
            steps = run.get("steps", [])
            for step in steps[seen:]:
                out.append(
                    {
                        "type": "step",
                        "agent": step.get("name"),
                        "data": {
                            "detail": step.get("detail", ""),
                            "status": step.get("status"),
                            "latency_ms": step.get("latency_ms"),
                            "attempts": step.get("attempts", 1),
                        },
                    }
                )
            seen = len(steps)
            state = str(run.get("state", ""))
            result = run.get("result") or {}
            if state == "awaiting_approval" and not waiting_announced:
                waiting_announced = True
                out.append(
                    {
                        "type": "approval_request",
                        "agent": "budget",
                        "data": {
                            "reason": result.get("message", "This step goes over the budget."),
                            "extra_usd": self.approval_extra_usd,
                        },
                    }
                )
            elif state != "awaiting_approval":
                waiting_announced = False
            if state in M3_TERMINAL:
                if state == "done":
                    out.append({"type": "result", "agent": None, "data": run.get("result")})
                    out.append({"type": "done", "agent": None, "data": {}})
                else:
                    reason = run.get("error") or result.get("reason") or f"run {state}"
                    out.append({"type": "error", "agent": None, "data": {"detail": reason}})
            for event in out:
                seq += 1
                yield {"seq": seq, **event}
            if state in M3_TERMINAL:
                return
            if out:
                last_emit = self._clock()
            elif self._clock() - last_emit >= KEEPALIVE_SECONDS:
                last_emit = self._clock()
                yield None
            self._sleep(self.poll_seconds)

    def action(self, run_id: str, user_id: str, name: str, body: dict[str, Any]) -> dict[str, Any]:
        resolved = self.resolve(run_id, user_id)
        if name == "approval":
            if not body.get("approve"):
                return {"status": "declined", "detail": "Nothing more was spent."}
            status, data = self.up.request(
                "POST", f"/runs/{resolved}/approve", json={"extra_usd": self.approval_extra_usd}
            )
            self._check(status, data)
            return {"status": "approved", "extra_usd": self.approval_extra_usd}
        raise NotSupportedError(f"{name} is not supported by the orchestrator yet")


class _Run:
    def __init__(self, owner: str, kind: str) -> None:
        self.id = uuid.uuid4().hex[:16]
        self.owner = owner
        self.kind = kind
        self.status = "running"
        self.result: dict[str, Any] | None = None
        self.events: list[dict[str, Any]] = []
        self.cond = threading.Condition()

    def emit(
        self, type_: str, agent: str | None = None, data: dict[str, Any] | None = None
    ) -> None:
        with self.cond:
            self.events.append(
                {"seq": len(self.events) + 1, "type": type_, "agent": agent, "data": data or {}}
            )
            self.cond.notify_all()


class DirectDiscover:
    def __init__(self, ideation: Upstream, discover_timeout: float = 240.0) -> None:
        self.ideation = ideation
        self.timeout = discover_timeout
        self._runs: dict[str, _Run] = {}
        self._lock = threading.Lock()

    def start(
        self, kind: str, user_id: str, token: str, profile: dict[str, Any], payload: dict[str, Any]
    ) -> dict[str, Any]:
        if kind != "discover":
            raise NotSupportedError("Validate needs the orchestrator (M3), which is not configured")
        run = _Run(user_id, kind)
        with self._lock:
            if len(self._runs) >= MAX_RUNS:
                self._runs.pop(next(iter(self._runs)))
            self._runs[run.id] = run
        threading.Thread(target=self._work, args=(run, profile, payload), daemon=True).start()
        return {"run_id": run.id, "status": run.status}

    def _work(self, run: _Run, profile: dict[str, Any], payload: dict[str, Any]) -> None:
        run.emit("step", "gateway", {"detail": "discover started"})
        try:
            status, body = self.ideation.request(
                "POST",
                "/discover",
                json={"profile": profile, "rounds": 3, **payload},
                timeout=self.timeout,
            )
        except UpstreamError as exc:
            run.status = "failed"
            run.emit("error", None, {"detail": str(exc)})
            return
        if status >= 400:
            run.status = "failed"
            run.emit("error", None, {"detail": body})
            return
        for step in body.get("trace", []):
            run.emit("step", step.get("agent"), step)
        run.result = body
        run.status = "done"
        run.emit("result", None, body)
        run.emit("done", None, {"ideas": len(body.get("ideas", []))})

    def _find(self, run_id: str, user_id: str) -> _Run:
        run = self._runs.get(run_id)
        if run is None or run.owner != user_id:
            raise RunNotFoundError()
        return run

    def get(self, run_id: str, user_id: str) -> dict[str, Any]:
        run = self._find(run_id, user_id)
        return {"run_id": run.id, "kind": run.kind, "status": run.status, "result": run.result}

    def events(self, run_id: str, user_id: str) -> Iterator[dict[str, Any] | None]:
        run = self._find(run_id, user_id)
        index = 0
        while True:
            with run.cond:
                if index >= len(run.events):
                    run.cond.wait(timeout=KEEPALIVE_SECONDS)
                batch = run.events[index:]
            if not batch:
                yield None  # keepalive
                continue
            for event in batch:
                index += 1
                yield event
                if event["type"] in TERMINAL:
                    return

    def action(self, run_id: str, user_id: str, name: str, body: dict[str, Any]) -> dict[str, Any]:
        self._find(run_id, user_id)
        raise NotSupportedError(f"{name} needs the orchestrator (M3), which is not configured")
