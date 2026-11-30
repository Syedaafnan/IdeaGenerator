"""Minimal Ollama client for drafting ideas and labels with a local model."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

DEFAULT_URL = "http://localhost:11434"


class OllamaError(RuntimeError):
    pass


def chat_json(
    messages: list[dict[str, str]],
    *,
    model: str,
    base_url: str = DEFAULT_URL,
    temperature: float = 0.2,
    timeout: float = 180.0,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Ask for one JSON object. Returns the parsed object or raises OllamaError."""
    body = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": "json",
        "options": {"temperature": temperature, "num_ctx": 4096},
    }
    # OLLAMA_NUM_GPU=0 forces CPU only. Useful when the GPU cannot allocate memory.
    num_gpu = os.environ.get("OLLAMA_NUM_GPU")
    if num_gpu is not None:
        body["options"]["num_gpu"] = int(num_gpu)  # type: ignore[index]
    owns = client is None
    http = client or httpx.Client(timeout=timeout)
    try:
        resp = http.post(f"{base_url}/api/chat", json=body)
        resp.raise_for_status()
        content = resp.json()["message"]["content"]
        parsed = json.loads(content)
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise OllamaError(f"{type(exc).__name__}: {exc}") from exc
    finally:
        if owns:
            http.close()
    if not isinstance(parsed, dict):
        raise OllamaError("model did not return a JSON object")
    return parsed
