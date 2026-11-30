# Fine-tuning pipeline (M10t)

Builds the training data, drafts labels, trains a LoRA adapter on the local GPU, evaluates it against the base model and a hosted model, and serves it. Every step is a documented command.

## What is trained

A scoring model that reads one rubric dimension, an idea, a student profile, computed features and evidence (shown as short references E1, E2, ...) and answers with one JSON object: score in half points, confidence, evidence references, one sentence of rationale. It abstains when it cannot judge. The verdict is never decided by this model, only by the plain-code verdict engine.

Base model: `Qwen2.5-1.5B-Instruct` (Apache 2.0), LoRA on all attention and MLP projections, bf16, on an 8 GB GPU.

## Data

| Step | Command (from `jobs/finetune`, repo venv) | Output |
|---|---|---|
| Ideas | `python -m finetune_jobs.cli ideas --model llama3.1:8b` | `data/ideas.jsonl` (topics from the scout config, three styles each: saturated, niche, ambitious) |
| Examples | `DATABASE_URL=... python -m finetune_jobs.cli examples` | `data/examples.jsonl` (one per idea and dimension, evidence from the knowledge base, features computed in code) |
| Draft labels | `python -m finetune_jobs.cli label --model llama3.1:8b` | `data/labelled.jsonl` (resumable, every draft validated: evidence refs must exist, otherwise it abstains) |
| Split | `python -m finetune_jobs.cli split --check 70` | `data/train.jsonl`, `val.jsonl`, `test.jsonl` (split by idea, never by example) and `data/to_check.csv` |

`--provider gemini` drafts with the hosted model instead (keys `KEY1`, `KEY2`, `KEY3` in the repo `.env`, tried in turn). Ollama must have the GPU free of other jobs, and `OLLAMA_NUM_GPU=0` forces CPU.

The drafted labels are not ground truth. At least 60 rows are checked by hand: fill `your_score` in `data/to_check.csv`, then run `python hand_check.py` to write `data/checked.jsonl`. Checked rows are taken from the validation and test splits first, so the held out numbers rest on hand-checked labels.

## Train

```
ollama stop llama3.1:8b                      # free the GPU
.venv-train\Scripts\python.exe train.py      # writes the adapter to ..\..\..\models\scorer-lora
```

The training environment is `jobs/finetune/.venv-train` (CUDA PyTorch, transformers, peft, accelerate, see `requirements-train.txt`). Loss is computed on the JSON reply only. Settings are in the saved `training.json`.

## Evaluate

```
.venv-train\Scripts\python.exe eval_models.py --model base
.venv-train\Scripts\python.exe eval_models.py --model tuned --adapter ..\..\..\models\scorer-lora
..\..\.venv\Scripts\python.exe eval_models.py --model hosted
..\..\.venv\Scripts\python.exe eval_models.py --table
```

The table reports mean absolute error, share within 1 point, valid JSON rate, share of answers citing only real evidence references, and seconds per answer.

## Serve

Merge the adapter into the base model, import it into Ollama and quantize, then point the scorer service at it (`MODEL_URL`, `MODEL_NAME=scorer`). See `merge_and_serve.md`.
