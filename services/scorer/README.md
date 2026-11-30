# M10 Scoring model service

The thin API in front of the fine-tuned scoring model. The model itself runs in its own container (llama.cpp server, Ollama or vLLM, anything with an OpenAI compatible `/v1/chat/completions`), so the model can be swapped without touching this service.

## What `POST /score` does

1. Takes one dimension, the idea, the student profile and the retrieved evidence.
2. If there is no evidence it abstains without calling any model.
3. Builds the prompt with the same code the training data was built with (`jobs/finetune/finetune_jobs`). Evidence is shown to the model as short references `E1`, `E2` and so on.
4. Asks the local model. The reply must be one JSON object, the score in half points, the confidence from 0 to 1, and references that exist. Otherwise it retries once.
5. If the local model still breaks the rules, it asks the hosted fallback (Gemini, keys in `KEY1`, `KEY2`, `KEY3`, tried in turn when one hits its limit).
6. If nothing valid comes back it abstains. It never invents a score.
7. Maps the references back to real evidence ids and returns a `DimensionScore` plus `served_by` (`local`, `hosted` or `none`), the number of attempts and the latency.

## Environment

| Variable | Meaning | Default |
|---|---|---|
| `MODEL_URL` | base URL of the model server | `http://scorer-model:8080` |
| `MODEL_NAME` | model name sent in the request | `scorer` |
| `KEY1`, `KEY2`, `KEY3` | hosted fallback keys (optional, from a secret) | none |
| `HOSTED_MODEL` | hosted model name | `gemini-3.5-flash-lite` |
| `RUBRIC_DIR` | folder with the rubric files | `/app/rubrics` in the image |

`/ready` answers 200 when the local model server responds, or when a hosted fallback exists.

## Tests

```
pip install -r requirements.txt
pytest
```

The tests use fake backends and a mocked HTTP layer, so no model or network is needed.
