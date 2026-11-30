"""Merge the trained LoRA adapter into the base model and save full weights."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

ROOT = Path(__file__).resolve().parents[3]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", type=Path, default=ROOT / "models" / "Qwen2.5-1.5B-Instruct")
    p.add_argument("--adapter", type=Path, default=ROOT / "models" / "scorer-lora")
    p.add_argument("--out", type=Path, default=ROOT / "models" / "scorer-merged")
    args = p.parse_args()
    cfg = json.loads((args.adapter / "adapter_config.json").read_text(encoding="utf-8"))
    trained_on = Path(str(cfg.get("base_model_name_or_path", ""))).name
    if trained_on and trained_on != args.base.name:  # R20: never merge onto a different base
        raise SystemExit(f"adapter was trained on {trained_on}, not {args.base.name}")
    model = AutoModelForCausalLM.from_pretrained(args.base, torch_dtype=torch.bfloat16)
    merged = PeftModel.from_pretrained(model, args.adapter).merge_and_unload()
    args.out.mkdir(parents=True, exist_ok=True)
    merged.save_pretrained(args.out, safe_serialization=True)
    AutoTokenizer.from_pretrained(args.base).save_pretrained(args.out)
    print(f"merged model saved to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
