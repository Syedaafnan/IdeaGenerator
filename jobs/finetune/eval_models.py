"""Compare the base model, the fine-tuned model and the hosted model on the held out test split.

Run from jobs/finetune:
  .venv-train\\Scripts\\python.exe eval_models.py --model base
  .venv-train\\Scripts\\python.exe eval_models.py --model tuned --adapter ..\\..\\..\\models\\scorer-lora
  ..\\.venv\\Scripts\\python.exe eval_models.py --model hosted
  ..\\.venv\\Scripts\\python.exe eval_models.py --table

Truth is the hand-checked score when data/checked.jsonl has one, otherwise the drafted label (the
table says how many rows were checked). Metrics: mean absolute error, share within 1 point, valid
JSON rate, share of answers that cite only real evidence references, and seconds per answer.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parent / "data"
RESULTS = Path(__file__).resolve().parent / "results"
BASE = Path(__file__).resolve().parents[3] / "models" / "Qwen2.5-1.5B-Instruct"


def read_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").split("\n") if x.strip()]


def truth_for(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    checked = {r["example_id"]: r for r in read_rows(DATA / "checked.jsonl")}
    out = []
    for r in rows:
        label = checked[r["example_id"]]["label"] if r["example_id"] in checked else r["label"]
        out.append({**r, "truth": label, "was_checked": r["example_id"] in checked})
    return out


def refs_of(row: dict[str, Any]) -> set[str]:
    return set(row["evidence_refs"])


def score_answer(text: str, row: dict[str, Any]) -> dict[str, Any]:
    """Judge one raw answer against the truth."""
    result: dict[str, Any] = {"valid_json": False, "real_refs": False, "error": None}
    try:
        parsed = json.loads(text.strip().strip("`").removeprefix("json").strip())
        if not isinstance(parsed, dict):
            raise ValueError
    except ValueError:
        return result
    result["valid_json"] = True
    if parsed.get("abstain") is True:
        result["real_refs"] = True
        result["abstained"] = True
        return result
    ids = parsed.get("evidence_ids")
    result["real_refs"] = (
        isinstance(ids, list) and bool(ids) and all(i in refs_of(row) for i in ids)
    )
    score, truth = parsed.get("score"), row["truth"].get("score")
    if isinstance(score, int | float) and not isinstance(score, bool) and truth is not None:
        result["error"] = abs(float(score) - float(truth))
    return result


def generate_local(
    model_kind: str, adapter: Path | None, rows: list[dict[str, Any]]
) -> list[tuple[str, float]]:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(BASE)
    model = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.bfloat16).to("cuda")
    if model_kind == "tuned":
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, adapter)
    model.eval()
    out = []
    for row in rows:
        msgs = row["messages"][:-1]
        ids = tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt")
        ids = (ids["input_ids"] if hasattr(ids, "input_ids") else ids).to("cuda")
        started = time.monotonic()
        with torch.no_grad():
            gen = model.generate(ids, max_new_tokens=200, do_sample=False)
        out.append(
            (
                tok.decode(gen[0][ids.shape[1] :], skip_special_tokens=True),
                time.monotonic() - started,
            )
        )
    return out


def generate_hosted(rows: list[dict[str, Any]], model: str) -> list[tuple[str, float]]:
    from finetune_jobs.gemini import GeminiPool, load_keys

    pool = GeminiPool(load_keys(), model)
    out = []
    for row in rows:
        started = time.monotonic()
        try:
            reply = json.dumps(pool.chat_json(row["messages"][:-1], temperature=0.0))
        except Exception as exc:
            reply = f"error: {type(exc).__name__}"
        out.append((reply, time.monotonic() - started))
    return out


def summarise(
    name: str, rows: list[dict[str, Any]], answers: list[tuple[str, float]]
) -> dict[str, Any]:
    judged = [score_answer(a, r) for (a, _), r in zip(answers, rows, strict=True)]
    errors = [j["error"] for j in judged if j["error"] is not None]
    n = len(rows)
    # R13: an invalid, abstained or score-less answer counts as the largest possible error (5),
    # so a model cannot look better by refusing to answer. Only rows with a true score count.
    scored = [(j, r) for j, r in zip(judged, rows, strict=True) if r["truth"].get("score") is not None]
    penalised = [j["error"] if j["error"] is not None else 5.0 for j, _ in scored]
    checked = [j["error"] if j["error"] is not None else 5.0 for j, r in scored if r["was_checked"]]
    return {
        "model": name,
        "examples": n,
        "hand_checked": sum(1 for r in rows if r["was_checked"]),
        "mae": round(statistics.mean(errors), 3) if errors else None,
        "mae_penalised": round(statistics.mean(penalised), 3) if penalised else None,
        "mae_hand_checked": round(statistics.mean(checked), 3) if checked else None,
        "answered": round(len(errors) / n, 3),
        "within_1": round(sum(1 for e in errors if e <= 1.0) / n, 3),
        "valid_json": round(sum(j["valid_json"] for j in judged) / n, 3),
        "real_refs": round(sum(j["real_refs"] for j in judged) / n, 3),
        "seconds_per_answer": round(statistics.mean(t for _, t in answers), 2),
    }


def table() -> None:
    rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(RESULTS.glob("*.json"))]
    print(
        "| model | examples | hand checked | MAE (answered) | MAE (penalised) | MAE (hand checked) | within 1 point | valid JSON | real evidence | s per answer |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(
            f"| {r['model']} | {r['examples']} | {r['hand_checked']} | {r['mae']} | {r.get('mae_penalised')} | "
            f"{r.get('mae_hand_checked')} | {r['within_1']} | "
            f"{r['valid_json']} | {r['real_refs']} | {r['seconds_per_answer']} |"
        )


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--model", choices=["base", "tuned", "hosted"])
    p.add_argument("--adapter", type=Path)
    p.add_argument("--hosted-model", default="gemini-3.5-flash-lite")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--table", action="store_true")
    args = p.parse_args()
    if args.table:
        table()
        return 0
    rows = truth_for(read_rows(DATA / "test.jsonl"))
    if args.limit:
        rows = rows[: args.limit]
    if args.model == "hosted":
        answers = generate_hosted(rows, args.hosted_model)
        name = f"hosted ({args.hosted_model})"
    else:
        answers = generate_local(args.model, args.adapter, rows)
        name = "base Qwen2.5-1.5B" if args.model == "base" else "fine-tuned Qwen2.5-1.5B (LoRA)"
    summary = summarise(name, rows, answers)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{args.model}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (RESULTS / f"{args.model}_answers.jsonl").write_text(
        "\n".join(
            json.dumps({"example_id": r["example_id"], "answer": a})
            for r, (a, _) in zip(rows, answers, strict=True)
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
