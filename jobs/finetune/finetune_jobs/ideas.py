"""Make a varied set of student project ideas from the collected topics, with a local model."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from typing import Any

from finetune_jobs.ollama import OllamaError

ChatFn = Callable[[list[dict[str, str]]], dict[str, Any]]

STYLES = [
    ("saturated", "a clone of a very well known product that many tools already offer"),
    ("niche", "a narrow, specific tool for a small audience with a real unmet need"),
    ("ambitious", "a large, risky or regulated idea that would be hard for one student"),
]
SYSTEM = (
    "You invent project ideas for university students. Reply with one JSON object: "
    '{"title": str, "description": str (two sentences), "target_user": str, '
    '"core_features": [3 to 5 short strings], "estimated_hours": number (realistic build hours)}.'
)
_SLUG = re.compile(r"[^a-z0-9]+")


def idea_id(topic: str, style: str, title: str) -> str:
    digest = hashlib.sha1(f"{topic}|{style}|{title}".encode()).hexdigest()[:8]
    return f"idea-{_SLUG.sub('-', topic.lower()).strip('-')[:24]}-{style}-{digest}"


def valid_idea(raw: dict[str, Any]) -> bool:
    feats = raw.get("core_features")
    hours = raw.get("estimated_hours")
    return (
        all(
            isinstance(raw.get(k), str) and raw[k].strip()
            for k in ("title", "description", "target_user")
        )
        and isinstance(feats, list)
        and 2 <= len(feats) <= 6
        and all(isinstance(f, str) and f.strip() for f in feats)
        and isinstance(hours, int | float)
        and not isinstance(hours, bool)
        and 1 <= hours <= 2000
    )


def make_idea(topic: str, style: str, description: str, chat: ChatFn) -> dict[str, Any] | None:
    user = f"Topic: {topic}. Invent {description}. Make it specific, not generic."
    try:
        raw = chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}])
    except OllamaError:
        return None
    if not valid_idea(raw):
        return None
    return {
        "idea_id": idea_id(topic, style, raw["title"]),
        "topic": topic,
        "style": style,
        "title": raw["title"].strip(),
        "description": raw["description"].strip(),
        "target_user": raw["target_user"].strip(),
        "core_features": [f.strip() for f in raw["core_features"]],
        "estimated_hours": float(raw["estimated_hours"]),
    }


def generate_ideas(
    topics: list[str],
    chat: ChatFn,
    per_topic: int = 3,
    on_idea: Callable[[dict[str, Any]], None] | None = None,
    skip: set[tuple[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Make ideas for each topic and style. Pairs in `skip` already exist and are not repeated."""
    ideas: list[dict[str, Any]] = []
    seen: set[str] = set()
    for topic in topics:
        for style, description in STYLES[:per_topic]:
            if skip and (topic, style) in skip:
                continue
            idea = make_idea(topic, style, description, chat)
            if idea and idea["idea_id"] not in seen:
                seen.add(idea["idea_id"])
                ideas.append(idea)
                if on_idea:
                    on_idea(idea)  # saved at once, so a crash loses nothing
    return ideas
