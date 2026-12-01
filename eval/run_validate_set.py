"""Run eval/validate_set.yaml through the running system and record predicted verdicts.

Needs the cluster (or compose) up and the gateway reachable, for example:
  kubectl -n idea-validator port-forward svc/gateway 18080:80
  python eval/run_validate_set.py --gateway http://127.0.0.1:18080 --out eval/results/validate_run.json

Each idea is sent as the profile it names (jobs/finetune/finetune_jobs/profiles.py), through the
real gateway, so the result covers every service. The run is resumable: ideas already in the
output file are skipped. Then the file can be sent to AgentOps /eval/confusion (see --confusion).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "jobs" / "finetune"))

from finetune_jobs.profiles import PROFILES  # noqa: E402  (needs the sys.path setup above)

EMAIL = "validate.set@example.com"
PASSWORD = "validate-set-pw-123"


def call(base: str, method: str, path: str, body: Any = None, token: str | None = None) -> Any:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data, headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()[:300].decode("utf-8", "replace")


def login(base: str) -> str:
    status, data = call(base, "POST", "/api/auth/signup", {"email": EMAIL, "password": PASSWORD})
    if status != 201:
        status, data = call(base, "POST", "/api/auth/login", {"email": EMAIL, "password": PASSWORD})
    if status not in (200, 201) or not isinstance(data, dict):
        raise SystemExit(f"cannot sign in: {status} {data}")
    return str(data.get("token") or data.get("access_token"))


def set_profile(base: str, token: str, profile_id: str) -> None:
    p = next(x for x in PROFILES if x["profile_id"] == profile_id)
    body = {
        "goal": p["goal"],
        "weekly_hours": p["weekly_hours"],
        "weeks_available": p["weeks_available"],
        "skills": p["skills"],
        "interests": p.get("wants_to_learn", []),
        "compute": p["compute"],
    }
    status, data = call(base, "PUT", "/api/profile", body, token)
    if status != 200:
        raise SystemExit(f"cannot set profile {profile_id}: {status} {data}")


def run_one(base: str, token: str, idea: dict[str, Any], wait_s: int) -> dict[str, Any]:
    body = {
        "idea": {
            "title": idea["title"],
            "description": idea["description"],
            "target_user": idea["target_user"],
            "core_features": idea["core_features"],
            "estimated_hours": idea["estimated_hours"],
        },
        "idea_id": idea["id"],
    }
    status, data = call(base, "POST", "/api/runs/validate", body, token)
    if status != 202 or not isinstance(data, dict):
        return {"state": "submit_failed", "detail": str(data)[:200]}
    run_id = data["run_id"]
    deadline = time.time() + wait_s
    run: Any = {}
    while time.time() < deadline:
        time.sleep(4)
        status, run = call(base, "GET", f"/api/runs/{run_id}", token=token)
        if isinstance(run, dict) and run.get("state") in ("done", "failed", "blocked"):
            break
    if not isinstance(run, dict):
        return {"run_id": run_id, "state": "poll_failed"}
    result = run.get("result") or {}
    verdict = result.get("verdict") or {}
    return {
        "run_id": run_id,
        "state": run.get("state"),
        "predicted": verdict.get("verdict"),
        "score": verdict.get("score"),
        "confidence": verdict.get("confidence"),
        "gate_facts": result.get("gate_facts"),
        "error": run.get("error"),
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--gateway", default="http://127.0.0.1:18080")
    p.add_argument("--set", type=Path, default=ROOT / "eval" / "validate_set.yaml")
    p.add_argument("--out", type=Path, default=ROOT / "eval" / "results" / "validate_run.json")
    p.add_argument("--wait", type=int, default=300, help="seconds to wait per idea")
    p.add_argument("--limit", type=int, default=0)
    args = p.parse_args()

    ideas = yaml.safe_load(args.set.read_text(encoding="utf-8"))["ideas"]
    if args.limit:
        ideas = ideas[: args.limit]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    done: dict[str, Any] = {}
    if args.out.exists():
        done = {r["id"]: r for r in json.loads(args.out.read_text(encoding="utf-8"))["results"]}
    token = login(args.gateway)
    # group by profile so each profile version is created once
    current = None
    for idea in sorted(ideas, key=lambda i: i["profile_id"]):
        if idea["id"] in done and done[idea["id"]].get("predicted"):
            continue
        if current != idea["profile_id"]:
            set_profile(args.gateway, token, idea["profile_id"])
            current = idea["profile_id"]
        started = time.time()
        out = run_one(args.gateway, token, idea, args.wait)
        out.update(
            id=idea["id"],
            group=idea["group"],
            expected=idea["expected_verdict"],
            profile_id=idea["profile_id"],
            naive_model_trap=idea.get("naive_model_trap", False),
            seconds=round(time.time() - started),
        )
        done[idea["id"]] = out
        args.out.write_text(
            json.dumps({"results": list(done.values())}, indent=1, default=str), encoding="utf-8"
        )
        print(f"{idea['id']} expected {out['expected']} got {out.get('predicted')} "
              f"({out['seconds']} s)", flush=True)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
