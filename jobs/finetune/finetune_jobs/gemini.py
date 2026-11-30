"""Gemini client with several API keys as fallbacks. Keys live in the repo .env, never in code.

Keys are read from the environment or from .env: KEY1, KEY2, KEY3. When one key hits its limit
(HTTP 429) or is refused, the next key is used. A key that hit a limit rests for a while.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from finetune_jobs.ollama import OllamaError

BASE = "https://generativelanguage.googleapis.com/v1beta/models"
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
KEY_NAMES = ("KEY1", "KEY2", "KEY3")
RETRYABLE = {429, 500, 502, 503, 504}


class GeminiError(OllamaError):
    """Subclass of OllamaError so the labeler treats both providers the same way."""


def load_keys(env_file: Path = ENV_FILE) -> list[str]:
    values: dict[str, str] = {}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").split("\n"):
            if "=" in line and not line.lstrip().startswith("#"):
                name, value = line.split("=", 1)
                values[name.strip()] = value.strip().strip('"').strip("'")
    keys = [os.environ.get(n) or values.get(n, "") for n in KEY_NAMES]
    return [k for k in keys if k]


def to_gemini(messages: list[dict[str, str]]) -> dict[str, Any]:
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    contents = [
        {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
        for m in messages
        if m["role"] != "system"
    ]
    body: dict[str, Any] = {"contents": contents}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    return body


class GeminiPool:
    def __init__(
        self,
        keys: list[str],
        model: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        cooldown: float = 65.0,
    ) -> None:
        if not keys:
            raise GeminiError("no Gemini keys found (KEY1, KEY2, KEY3 in .env)")
        self.keys = keys
        self.model = model
        self._client = client or httpx.Client(timeout=90.0)
        self._sleep = sleep
        self._clock = clock
        self._cooldown = cooldown
        self._rest_until = [0.0] * len(keys)
        self._current = 0
        self.uses = [0] * len(keys)

    def _pick(self) -> int:
        """The next key that is not resting, starting from the current one."""
        now = self._clock()
        for step in range(len(self.keys)):
            i = (self._current + step) % len(self.keys)
            if self._rest_until[i] <= now:
                return i
        soonest = min(self._rest_until)
        self._sleep(max(soonest - now, 0.5))
        return self._rest_until.index(soonest)

    def chat_json(
        self, messages: list[dict[str, str]], temperature: float = 0.2, attempts: int = 8
    ) -> dict[str, Any]:
        body = to_gemini(messages)
        body["generationConfig"] = {
            "temperature": temperature,
            "responseMimeType": "application/json",
        }
        last = "no attempt made"
        for _ in range(attempts):
            i = self._pick()
            self._current = i
            try:
                resp = self._client.post(
                    f"{BASE}/{self.model}:generateContent",
                    headers={"x-goog-api-key": self.keys[i]},
                    json=body,
                )
            except httpx.HTTPError as exc:
                last = f"network error {type(exc).__name__}"
                self._sleep(2.0)
                continue
            if resp.status_code == 200:
                self.uses[i] += 1
                return self._parse(resp.json())
            last = f"HTTP {resp.status_code}"
            if resp.status_code in (401, 403):
                self._rest_until[i] = self._clock() + 3600  # key refused: rest it for an hour
                self._current = (i + 1) % len(self.keys)
            elif resp.status_code in RETRYABLE:
                self._rest_until[i] = self._clock() + (
                    self._cooldown if resp.status_code == 429 else 5
                )
                self._current = (i + 1) % len(self.keys)
            else:
                raise GeminiError(f"{last}: {self._safe(resp.text)}")
        raise GeminiError(f"all attempts failed, last: {last}")

    @staticmethod
    def _safe(text: str) -> str:
        return text[:200]

    @staticmethod
    def _parse(data: dict[str, Any]) -> dict[str, Any]:
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
        except (KeyError, IndexError, ValueError) as exc:
            raise GeminiError(f"unusable reply: {type(exc).__name__}") from exc
        if not isinstance(parsed, dict):
            raise GeminiError("reply was not a JSON object")
        return parsed
