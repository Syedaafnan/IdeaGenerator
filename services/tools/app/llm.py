"""Hosted language model proxy. Only the Tool Layer (M5) reaches the internet, so a service that
wants a hosted model (the scorer fallback) calls this proxy instead of calling Gemini itself.

Rules kept here:

* One fixed host (generativelanguage.googleapis.com). The caller never supplies a URL, so the proxy
  cannot be pointed at another site.
* Keys come from the environment (KEY1, KEY2, KEY3) and are never logged or returned. They are tried
  in turn. A key that is out of quota (429) or refused (401, 403) rests for a while, and a server
  error moves on to the next key without resting the key.
* Prompts and replies are never logged. Only counters and status codes are.
* Size limit (characters and messages), a per minute rate limit and a timeout.
* The reply carries token counts and an estimated cost (0 on the free tier, or from the prices in
  LLM_PRICE_IN_PER_M and LLM_PRICE_OUT_PER_M), so callers can feed their budget records.
"""

from __future__ import annotations

import logging
import os
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger("tools.llm")

GEMINI_HOST = "https://generativelanguage.googleapis.com"
KEY_NAMES = ("KEY1", "KEY2", "KEY3")
# Model names change: set GEMINI_MODEL when this one is gone.
DEFAULT_MODEL = "gemini-3.5-flash-lite"
QUOTA_REST_SECONDS = 60.0
REFUSED_REST_SECONDS = 3600.0
RETRYABLE = {500, 502, 503, 504}


class LLMError(Exception):
    """The proxy could not give a reply. `status_code` is what the caller receives."""

    def __init__(
        self, status_code: int, message: str, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.headers = headers or {}


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float = Field(default=0.0, ge=0.0, le=1.0)
    json_mode: bool = Field(default=False, alias="json")

    model_config = {"populate_by_name": True}


class ChatReply(BaseModel):
    text: str
    model: str
    cost_usd: float
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass(frozen=True)
class LLMSettings:
    keys: tuple[str, ...] = field(default=(), repr=False)  # never shown in a log or a traceback
    model: str = DEFAULT_MODEL
    max_chars: int = 30_000
    max_messages: int = 8
    max_output_tokens: int = 600
    rate_per_minute: int = 30
    timeout_seconds: float = 60.0
    price_in_per_million: float = 0.0
    price_out_per_million: float = 0.0
    host: str = field(default=GEMINI_HOST, repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> LLMSettings:
        env = os.environ if env is None else env

        def num(name: str, default: float) -> float:
            raw = (env.get(name) or "").strip()
            if not raw:
                return default
            try:
                return float(raw)
            except ValueError as exc:
                raise RuntimeError(f"{name} must be a number") from exc

        keys = tuple(k for k in (env.get(n, "").strip() for n in KEY_NAMES) if k)
        return cls(
            keys=keys,
            model=(env.get("GEMINI_MODEL") or "").strip() or DEFAULT_MODEL,
            max_chars=int(num("LLM_MAX_CHARS", 30_000)),
            max_messages=int(num("LLM_MAX_MESSAGES", 8)),
            max_output_tokens=int(num("LLM_MAX_OUTPUT_TOKENS", 600)),
            rate_per_minute=int(num("LLM_RATE_PER_MINUTE", 30)),
            timeout_seconds=num("LLM_TIMEOUT_SECONDS", 60.0),
            price_in_per_million=num("LLM_PRICE_IN_PER_M", 0.0),
            price_out_per_million=num("LLM_PRICE_OUT_PER_M", 0.0),
        )


class LLMClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        settings: LLMSettings,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self.settings = settings
        self._clock = clock
        self._calls: deque[float] = deque()
        self._rest_until = [0.0] * len(settings.keys)
        self._current = 0
        self.calls_served = 0
        self.key_rotations = 0

    @property
    def configured(self) -> bool:
        return bool(self.settings.keys)

    def _check_request(self, req: ChatRequest) -> None:
        s = self.settings
        if len(req.messages) > s.max_messages:
            raise LLMError(413, f"At most {s.max_messages} messages are accepted.")
        if sum(len(m.content) for m in req.messages) > s.max_chars:
            raise LLMError(413, f"The messages are longer than {s.max_chars} characters.")

    def _check_rate(self) -> None:
        now = self._clock()
        while self._calls and now - self._calls[0] >= 60.0:
            self._calls.popleft()
        if len(self._calls) >= self.settings.rate_per_minute:
            wait = max(1, int(60.0 - (now - self._calls[0])) + 1)
            raise LLMError(
                429,
                f"More than {self.settings.rate_per_minute} model calls per minute.",
                {"Retry-After": str(wait)},
            )
        self._calls.append(now)

    def _body(self, req: ChatRequest) -> dict[str, Any]:
        system = "\n".join(m.content for m in req.messages if m.role == "system")
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in req.messages
            if m.role != "system"
        ]
        if not contents:
            raise LLMError(422, "At least one user message is needed.")
        config: dict[str, Any] = {
            "temperature": req.temperature,
            "maxOutputTokens": self.settings.max_output_tokens,
        }
        if req.json_mode:
            config["responseMimeType"] = "application/json"
        body: dict[str, Any] = {"contents": contents, "generationConfig": config}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        return body

    def _key_order(self) -> list[int]:
        now = self._clock()
        n = len(self.settings.keys)
        return [
            i
            for i in ((self._current + step) % n for step in range(n))
            if self._rest_until[i] <= now
        ]

    async def chat(self, req: ChatRequest) -> ChatReply:
        if not self.configured:
            raise LLMError(502, "No hosted model keys are configured (KEY1 to KEY3).")
        self._check_request(req)
        body = self._body(req)
        self._check_rate()
        s = self.settings
        url = f"{s.host}/v1beta/models/{s.model}:generateContent"
        order = self._key_order()
        if not order:
            raise LLMError(
                502, "Every hosted model key is resting after a refusal or a quota error."
            )
        for position, i in enumerate(order):
            try:
                resp = await self._http.post(
                    url,
                    json=body,
                    headers={"x-goog-api-key": s.keys[i]},
                    timeout=s.timeout_seconds,
                )
            except httpx.HTTPError as exc:
                logger.warning("hosted model call failed on key %d: %s", i + 1, type(exc).__name__)
                self._rotate(position, order)
                continue
            if resp.status_code == 200:
                self._current = i
                self.calls_served += 1
                return self._reply(resp)
            logger.warning("hosted model answered %d on key %d", resp.status_code, i + 1)
            if resp.status_code == 429:
                self._rest_until[i] = self._clock() + QUOTA_REST_SECONDS
            elif resp.status_code in (401, 403):
                self._rest_until[i] = self._clock() + REFUSED_REST_SECONDS
            elif resp.status_code not in RETRYABLE:
                # A bad request will not improve with another key.
                raise LLMError(
                    502, f"The hosted model refused the request (HTTP {resp.status_code})."
                )
            self._rotate(position, order)
        raise LLMError(502, "The hosted model could not answer with any key.")

    def _rotate(self, position: int, order: list[int]) -> None:
        self.key_rotations += 1
        if position + 1 < len(order):
            self._current = order[position + 1]

    def _reply(self, resp: httpx.Response) -> ChatReply:
        try:
            data = resp.json()
            text = str(data["candidates"][0]["content"]["parts"][0]["text"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError(502, "The hosted model gave an empty or unusable reply.") from exc
        usage = data.get("usageMetadata") or {}
        tin = int(usage.get("promptTokenCount") or 0)
        tout = int(usage.get("candidatesTokenCount") or 0)
        s = self.settings
        cost = (tin * s.price_in_per_million + tout * s.price_out_per_million) / 1_000_000
        return ChatReply(
            text=text, model=s.model, cost_usd=round(cost, 8), tokens_in=tin, tokens_out=tout
        )
