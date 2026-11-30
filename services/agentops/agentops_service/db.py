"""SQLite repository for traces, budgets and the registry (one replica, file on a volume)."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    started_at TEXT NOT NULL,
    agent TEXT NOT NULL,
    kind TEXT NOT NULL,
    cost_usd REAL NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    body TEXT NOT NULL,
    UNIQUE (run_id, step_id)
);
CREATE INDEX IF NOT EXISTS traces_run ON traces (run_id, started_at);
CREATE TABLE IF NOT EXISTS budgets (
    run_id TEXT PRIMARY KEY,
    limit_usd REAL NOT NULL,
    approved_extra_usd REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS registry (
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    version INTEGER NOT NULL,
    content TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (kind, name, version)
);
"""


class Db:
    def __init__(self, path: str) -> None:
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self.tx() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def query(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def ping(self) -> bool:
        try:
            self.query("SELECT 1")
        except sqlite3.Error:
            return False
        return True


def dumps(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, default=str)
