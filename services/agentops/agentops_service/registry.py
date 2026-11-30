"""Registry of prompts and rubrics. Every change is a new numbered version, never an overwrite."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from agentops_service.db import Db

Kind = Literal["prompt", "rubric"]


class RegistryIn(BaseModel):
    content: str = Field(min_length=1, max_length=200_000)
    note: str = Field(default="", max_length=500)


class RegistryItem(BaseModel):
    kind: Kind
    name: str
    version: int
    content: str
    sha256: str
    note: str
    created_at: str


def digest(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def _item(r: sqlite3.Row) -> RegistryItem:
    return RegistryItem(
        kind=r["kind"],
        name=r["name"],
        version=r["version"],
        content=r["content"],
        sha256=r["sha256"],
        note=r["note"],
        created_at=r["created_at"],
    )


def publish(db: Db, kind: Kind, name: str, body: RegistryIn) -> tuple[RegistryItem, bool]:
    """Store a new version. Identical content to the latest version is not stored again."""
    sha = digest(body.content)
    created = datetime.now(UTC).isoformat()
    with db.tx() as c:  # read the latest version and insert in one transaction (R22)
        row = c.execute(
            "SELECT * FROM registry WHERE kind = ? AND name = ? "
            "ORDER BY version DESC LIMIT 1",
            (kind, name),
        ).fetchone()
        if row is not None and row["sha256"] == sha:
            return _item(row), False
        version = (row["version"] + 1) if row else 1
        c.execute(
            "INSERT INTO registry (kind, name, version, content, sha256, note, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (kind, name, version, body.content, sha, body.note, created),
        )
    return RegistryItem(
        kind=kind,
        name=name,
        version=version,
        content=body.content,
        sha256=sha,
        note=body.note,
        created_at=created,
    ), True


def get(db: Db, kind: Kind, name: str, version: int | None = None) -> RegistryItem | None:
    if version is None:
        rows = db.query(
            "SELECT * FROM registry WHERE kind = ? AND name = ? ORDER BY version DESC LIMIT 1",
            (kind, name),
        )
    else:
        rows = db.query(
            "SELECT * FROM registry WHERE kind = ? AND name = ? AND version = ?",
            (kind, name, version),
        )
    return _item(rows[0]) if rows else None


def versions(db: Db, kind: Kind, name: str) -> list[RegistryItem]:
    rows = db.query(
        "SELECT * FROM registry WHERE kind = ? AND name = ? ORDER BY version", (kind, name)
    )
    return [_item(r) for r in rows]


def names(db: Db, kind: Kind) -> list[str]:
    rows = db.query("SELECT DISTINCT name FROM registry WHERE kind = ? ORDER BY name", (kind,))
    return [r["name"] for r in rows]
