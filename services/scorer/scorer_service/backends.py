"""Model backends. The scorer talks to any server with an OpenAI compatible chat endpoint.

The fine-tuned model runs in its own container (llama.cpp server, Ollama or vLLM). A hosted
model (Gemini) is the fallback when the local reply breaks the output rules.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

import httpx

Messages = list[dict[str, str]]


class BackendError(RuntimeError):
    """The backend could not give a usable reply."""


class Backend(Protocol):
    name: str

    def complete(self, messages: Messages) -> str:
        """Return the raw text of the assistant reply."""
        ...

    def ping(self) -> bool: ...


class OpenAICompatBackend:
    """Chat completions over HTTP: POST {base_url}/v1/chat/completions."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        name: str = "local",
        client: httpx.Client | None = None,
        timeout: float = 120.0,
    ) -> None:
        self.name = name
        self._url = base_url.rstrip("/")
        self._model = model
        self._client = client or httpx.Client(timeout=timeout)

    def complete(self, messages: Messages) -> str:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": 300,
            "response_format": {"type": "json_object"},
        }
        try:
            resp = self._client.post(f"{self._url}/v1/chat/completions", json=body)
            resp.raise_for_status()
            return str(resp.json()["choices"][0]["message"]["content"])
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise BackendError(f"{self.name}: {type(exc).__name__}") from exc

    def ping(self) -> bool:
        try:
            return self._client.get(f"{self._url}/v1/models", timeout=5.0).status_code < 500
        except httpx.HTTPError:
            return False


class GeminiBackend:
    """Hosted fallback. Keys come from the environment (KEY1, KEY2, KEY3), never from code."""

    name = "hosted"

    def __init__(self, keys: list[str], model: str, client: httpx.Client | None = None) -> None:
        if not keys:
            raise BackendError("no hosted keys configured")
        self._keys = keys
        self._model = model
        self._client = client or httpx.Client(timeout=90.0)

    def complete(self, messages: Messages) -> str:
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        body: dict[str, Any] = {
            "contents": [
                {"role": "user", "parts": [{"text": m["content"]}]}
                for m in messages
                if m["role"] == "user"
            ],
            "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:generateContent"
        )
        for key in self._keys:  # next key when one is out of quota or refused
            try:
                resp = self._client.post(url, headers={"x-goog-api-key": key}, json=body)
            except httpx.HTTPError:
                continue
            if resp.status_code == 200:
                try:
                    return str(resp.json()["candidates"][0]["content"]["parts"][0]["text"])
                except (KeyError, IndexError, ValueError) as exc:
                    raise BackendError("hosted: unusable reply") from exc
            if resp.status_code not in (401, 403, 429, 500, 502, 503, 504):
                raise BackendError(f"hosted: HTTP {resp.status_code}")
        raise BackendError("hosted: all keys failed")

    def ping(self) -> bool:
        # A real call would spend free-tier quota on every probe, so ready means a key is set.
        return bool(self._keys)


class ToolsProxyBackend:
    """Hosted fallback through M5, the only service allowed to reach the internet.

    POST {base_url}/llm/chat with the messages. M5 holds the keys and does the rotation.
    """

    name = "hosted"

    def __init__(self, base_url: str, client: httpx.Client | None = None) -> None:
        self._url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=90.0)

    def complete(self, messages: Messages) -> str:
        try:
            resp = self._client.post(
                f"{self._url}/llm/chat",
                json={"messages": messages, "temperature": 0.0, "json": True},
            )
        except httpx.HTTPError as exc:
            raise BackendError(f"hosted proxy: {type(exc).__name__}") from exc
        if resp.status_code != 200:
            raise BackendError(f"hosted proxy: HTTP {resp.status_code}")
        try:
            return str(resp.json()["text"])
        except (KeyError, ValueError) as exc:
            raise BackendError("hosted proxy: unusable reply") from exc

    def ping(self) -> bool:
        try:
            return self._client.get(f"{self._url}/ready", timeout=3.0).status_code < 500
        except httpx.HTTPError:
            return False


def parse_json_object(text: str) -> dict[str, Any]:
    """The reply must be one JSON object. Markdown fences are tolerated, nothing else."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").removeprefix("json").strip()
    try:
        parsed = json.loads(cleaned)
    except ValueError as exc:
        raise BackendError("reply is not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise BackendError("reply is not a JSON object")
    return parsed
