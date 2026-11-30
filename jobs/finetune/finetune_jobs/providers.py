"""Pick the model that drafts ideas and labels: a local Ollama model or Gemini with key fallback."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from finetune_jobs.gemini import GeminiPool, load_keys
from finetune_jobs.ollama import chat_json

ChatFn = Callable[[list[dict[str, str]]], dict[str, Any]]


def make_chat(provider: str, model: str, temperature: float) -> ChatFn:
    if provider == "gemini":
        pool = GeminiPool(load_keys(), model)

        def gemini_chat(messages: list[dict[str, str]]) -> dict[str, Any]:
            return pool.chat_json(messages, temperature=temperature)

        return gemini_chat

    def ollama_chat(messages: list[dict[str, str]]) -> dict[str, Any]:
        return chat_json(messages, model=model, temperature=temperature)

    return ollama_chat
