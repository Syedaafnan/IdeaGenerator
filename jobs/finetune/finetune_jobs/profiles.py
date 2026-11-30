"""A few student profiles. Each idea is paired with one so feasibility and learning vary."""

from __future__ import annotations

import hashlib
from typing import Any

PROFILES: list[dict[str, Any]] = [
    {
        "profile_id": "p-solo-busy",
        "goal": "course",
        "weekly_hours": 5,
        "weeks_available": 4,
        "skills": ["python", "sql"],
        "wants_to_learn": ["docker", "fastapi"],
        "compute": "laptop",
    },
    {
        "profile_id": "p-team-free",
        "goal": "startup",
        "weekly_hours": 20,
        "weeks_available": 10,
        "skills": ["python", "javascript", "react"],
        "wants_to_learn": ["kubernetes", "machine learning"],
        "compute": "laptop with gpu",
    },
    {
        "profile_id": "p-portfolio",
        "goal": "portfolio",
        "weekly_hours": 10,
        "weeks_available": 8,
        "skills": ["javascript", "html", "css"],
        "wants_to_learn": ["python", "databases", "apis"],
        "compute": "laptop",
    },
    {
        "profile_id": "p-data",
        "goal": "portfolio",
        "weekly_hours": 12,
        "weeks_available": 6,
        "skills": ["python", "pandas", "statistics"],
        "wants_to_learn": ["vector search", "docker"],
        "compute": "laptop",
    },
    {
        "profile_id": "p-mobile",
        "goal": "startup",
        "weekly_hours": 8,
        "weeks_available": 12,
        "skills": ["kotlin", "android"],
        "wants_to_learn": ["backend", "cloud"],
        "compute": "laptop",
    },
    {
        "profile_id": "p-beginner",
        "goal": "course",
        "weekly_hours": 6,
        "weeks_available": 3,
        "skills": ["python basics"],
        "wants_to_learn": ["web development", "git"],
        "compute": "laptop",
    },
]


def profile_for(idea_id: str) -> dict[str, Any]:
    """Stable choice: the same idea always gets the same profile."""
    index = int(hashlib.sha1(idea_id.encode()).hexdigest(), 16) % len(PROFILES)
    return dict(PROFILES[index])
