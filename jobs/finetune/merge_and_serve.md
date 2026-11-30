# Merge the adapter and serve the model

1. Merge the LoRA adapter into the base weights (run with `.venv-train`):

```
.venv-train\Scripts\python.exe merge.py
```

This writes `..\..\..\models\scorer-merged` (full weights in bf16, tokenizer included). It stays outside the repository.

2. Import it into Ollama and quantize. Ollama reads the safetensors directly:

```
ollama create scorer -q q4_K_M -f Modelfile
```

`Modelfile` (next to this file) points at the merged folder. After this `ollama run scorer` answers, and `http://localhost:11434/v1/chat/completions` with `"model": "scorer"` is the OpenAI compatible endpoint the scorer service uses.

3. Point the scorer service at it: `MODEL_URL=http://<ollama host>:11434`, `MODEL_NAME=scorer`.

For Kubernetes the model server is a separate Deployment (`scorer-model`, an Ollama container with the model imported from a volume). On kind there is no GPU, so it answers on CPU, a few seconds per score.
