from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


class LLMCache:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS llm_cache (
            content_sha256 TEXT PRIMARY KEY,
            payload TEXT NOT NULL
        )"""
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def get(self, content_sha256: str) -> dict[str, Any] | None:
        cur = self._conn.execute("SELECT payload FROM llm_cache WHERE content_sha256=?", (content_sha256,))
        row = cur.fetchone()
        if not row:
            return None
        return json.loads(row[0])

    def set(self, content_sha256: str, payload: dict[str, Any]) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO llm_cache (content_sha256, payload) VALUES (?,?)",
            (content_sha256, json.dumps(payload)),
        )
        self._conn.commit()
