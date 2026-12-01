# Decision 0003: Qwen2.5-1.5B-Instruct with QLoRA, served behind an OpenAI-compatible API

Date: 2026-11-29

## Context

Training must run on one laptop GPU (RTX 4060, 8 GB). Llama-3.2-1B needs a licence step on Hugging Face. The scorer must not depend on one model runtime.

## Decision

Fine-tune Qwen2.5-1.5B-Instruct (ungated, Apache 2.0) with QLoRA, merge, convert to GGUF and serve it in its own container. The scorer service talks to any OpenAI-compatible server through `MODEL_URL`, validates every reply against the schema, retries, then falls back to a hosted model (Gemini free tier, keys only in a Secret). Training prompts and serving prompts use one fixed format, with short evidence refs (E1 to E6) mapped back to real evidence ids.

## Alternatives

- Fine-tune a 3B or 8B model: does not fit 8 GB with usable sequence lengths.
- Google Colab: not used, the whole project runs on one laptop.

## Consequences

The model container can be swapped without changing the scorer. A small model may be weaker than the hosted one, so the comparison table reports base, fine-tuned and hosted, including a case where tuning did not help.
