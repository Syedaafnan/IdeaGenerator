"""LoRA fine-tuning of the scoring model on the local GPU.

Run from jobs/finetune with the training environment (see requirements-train.txt):
  .venv-train\\Scripts\\python.exe train.py --base "..\\..\\..\\models\\Qwen2.5-1.5B-Instruct"

The loss is computed on the assistant reply only (the JSON label). Training and validation
rows come from data/train.jsonl and data/val.jsonl (see README.md).
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path
from typing import Any

import torch
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

DATA = Path(__file__).resolve().parent / "data"
DEFAULT_BASE = Path(__file__).resolve().parents[3] / "models" / "Qwen2.5-1.5B-Instruct"
DEFAULT_OUT = Path(__file__).resolve().parents[3] / "models" / "scorer-lora"


def read_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").split("\n") if x.strip()]


def encode(tok: Any, messages: list[dict[str, str]], max_len: int) -> dict[str, list[int]] | None:
    """Token ids and labels. Everything before the assistant reply is masked with -100."""
    prompt_ids = tok.apply_chat_template(messages[:-1], add_generation_prompt=True, tokenize=True)
    full_ids = tok.apply_chat_template(messages, tokenize=True)
    if hasattr(prompt_ids, "input_ids"):
        prompt_ids, full_ids = prompt_ids["input_ids"], full_ids["input_ids"]
    if len(full_ids) > max_len:
        return None  # too long: skipped, and counted by the caller
    labels = [-100] * len(prompt_ids) + list(full_ids[len(prompt_ids) :])
    return {"input_ids": list(full_ids), "labels": labels}


def batchify(items: list[dict[str, list[int]]], pad: int, device: str) -> dict[str, torch.Tensor]:
    width = max(len(i["input_ids"]) for i in items)
    ids = torch.full((len(items), width), pad, dtype=torch.long)
    lab = torch.full((len(items), width), -100, dtype=torch.long)
    att = torch.zeros((len(items), width), dtype=torch.long)
    for n, item in enumerate(items):
        k = len(item["input_ids"])
        ids[n, :k] = torch.tensor(item["input_ids"])
        lab[n, :k] = torch.tensor(item["labels"])
        att[n, :k] = 1
    return {"input_ids": ids.to(device), "labels": lab.to(device), "attention_mask": att.to(device)}


def reply_loss(model: Any, batch: dict[str, torch.Tensor]) -> torch.Tensor:
    """Cross entropy on the reply tokens only, without the full vocabulary logits.

    The prompt is about 900 tokens and the reply about 70, but the usual `model(**batch).loss`
    builds logits for every position (1400 x 152k floats, several GB). That filled the 8 GB card
    and made training 3 times slower. Here the language model head is applied only to the
    positions that have a label. The result is the same loss.
    """
    inner = model.base_model.model  # the Qwen2ForCausalLM inside the PEFT wrapper
    hidden = inner.model(
        input_ids=batch["input_ids"], attention_mask=batch["attention_mask"], use_cache=False
    ).last_hidden_state
    targets = batch["labels"][:, 1:]
    keep = targets != -100
    logits = inner.lm_head(hidden[:, :-1][keep]).float()
    return torch.nn.functional.cross_entropy(logits, targets[keep])


@torch.no_grad()
def validation_loss(model: Any, data: list[dict[str, list[int]]], pad: int, device: str) -> float:
    model.eval()
    total, count = 0.0, 0
    for i in range(0, len(data), 4):
        batch = batchify(data[i : i + 4], pad, device)
        total += float(reply_loss(model, batch)) * len(data[i : i + 4])
        count += len(data[i : i + 4])
    model.train()
    return total / max(count, 1)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", type=Path, default=DEFAULT_BASE)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--train", type=Path, default=DATA / "train.jsonl")
    p.add_argument("--val", type=Path, default=DATA / "val.jsonl")
    p.add_argument("--epochs", type=int, default=3)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--max-len", type=int, default=2048)
    p.add_argument("--batch", type=int, default=2)
    p.add_argument("--accum", type=int, default=8)
    p.add_argument("--rank", type=int, default=16)
    p.add_argument("--seed", type=int, default=7)
    args = p.parse_args()

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cpu":
        print("WARNING: no usable GPU, training on CPU will be very slow")

    tok = AutoTokenizer.from_pretrained(args.base)
    pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
    model = AutoModelForCausalLM.from_pretrained(
        args.base, torch_dtype=torch.bfloat16 if device == "cuda" else torch.float32
    ).to(device)
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(
        model,
        LoraConfig(
            r=args.rank,
            lora_alpha=2 * args.rank,
            lora_dropout=0.05,
            target_modules=[
                "q_proj",
                "k_proj",
                "v_proj",
                "o_proj",
                "gate_proj",
                "up_proj",
                "down_proj",
            ],
            task_type="CAUSAL_LM",
        ),
    )
    model.print_trainable_parameters()

    def load(path: Path) -> list[dict[str, list[int]]]:
        rows = read_rows(path)
        enc = [encode(tok, r["messages"], args.max_len) for r in rows]
        kept = [e for e in enc if e is not None]
        print(f"{path.name}: {len(kept)} examples ({len(rows) - len(kept)} too long, skipped)")
        return kept

    train, val = load(args.train), load(args.val)
    params = [q for q in model.parameters() if q.requires_grad]
    opt = torch.optim.AdamW(params, lr=args.lr, weight_decay=0.0)
    steps_per_epoch = math.ceil(len(train) / (args.batch * args.accum))
    total_steps = steps_per_epoch * args.epochs
    warmup = max(1, total_steps // 20)

    def lr_at(step: int) -> float:
        if step < warmup:
            return args.lr * (step + 1) / warmup
        progress = (step - warmup) / max(1, total_steps - warmup)
        return args.lr * 0.5 * (1 + math.cos(math.pi * progress))

    model.train()
    step, started, history = 0, time.time(), []
    best_val, best_epoch = float("inf"), 0
    for epoch in range(args.epochs):
        random.shuffle(train)
        running, seen = 0.0, 0
        for i in range(0, len(train), args.batch):
            batch = batchify(train[i : i + args.batch], pad, device)
            loss = reply_loss(model, batch) / args.accum
            loss.backward()
            running += float(loss) * args.accum
            seen += 1
            if seen % args.accum == 0 or i + args.batch >= len(train):
                in_group = args.accum if seen % args.accum == 0 else seen % args.accum
                if in_group != args.accum:  # the last, shorter group: scale to its real size (R20)
                    for q in params:
                        if q.grad is not None:
                            q.grad.mul_(args.accum / in_group)
                for g in opt.param_groups:
                    g["lr"] = lr_at(step)
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                opt.step()
                opt.zero_grad(set_to_none=True)
                step += 1
                if step % 5 == 0:
                    print(
                        f"epoch {epoch + 1} step {step}/{total_steps} loss {running / seen:.4f}",
                        flush=True,
                    )
        val_loss = validation_loss(model, val, pad, device) if val else float("nan")
        history.append(
            {"epoch": epoch + 1, "train_loss": running / max(seen, 1), "val_loss": val_loss}
        )
        print(
            f"epoch {epoch + 1} done: train {history[-1]['train_loss']:.4f} val {val_loss:.4f}",
            flush=True,
        )
        if not val or val_loss <= best_val:  # keep the best validation epoch (R20)
            best_val, best_epoch = val_loss if val else best_val, epoch + 1
            args.out.mkdir(parents=True, exist_ok=True)
            model.save_pretrained(args.out)
            tok.save_pretrained(args.out)
            print(f"saved best epoch {best_epoch} to {args.out}", flush=True)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "training.json").write_text(
        json.dumps(
            {
                "args": {k: str(v) for k, v in vars(args).items()},
                "history": history,
                "best_epoch": best_epoch,
                "seconds": round(time.time() - started),
                "device": device,
                "examples": {"train": len(train), "val": len(val)},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"saved adapter to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
