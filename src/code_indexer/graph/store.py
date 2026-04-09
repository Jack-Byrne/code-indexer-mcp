from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS nodes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  repo_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  stable_key TEXT NOT NULL,
  path TEXT,
  name TEXT,
  language TEXT,
  start_line INTEGER,
  end_line INTEGER,
  content_sha256 TEXT,
  props TEXT,
  UNIQUE(repo_id, stable_key)
);
CREATE TABLE IF NOT EXISTS edges (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  repo_id TEXT NOT NULL,
  src_id INTEGER NOT NULL,
  dst_id INTEGER NOT NULL,
  kind TEXT NOT NULL,
  props TEXT,
  FOREIGN KEY(src_id) REFERENCES nodes(id) ON DELETE CASCADE,
  FOREIGN KEY(dst_id) REFERENCES nodes(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_nodes_repo_kind ON nodes(repo_id, kind);
CREATE INDEX IF NOT EXISTS idx_nodes_path ON nodes(path);
CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src_id);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst_id);
CREATE INDEX IF NOT EXISTS idx_edges_repo_kind ON edges(repo_id, kind);
CREATE UNIQUE INDEX IF NOT EXISTS idx_edges_unique ON edges(repo_id, src_id, dst_id, kind);
"""


@dataclass
class NodeRow:
    id: int
    repo_id: str
    kind: str
    stable_key: str
    path: str | None
    name: str | None
    language: str | None
    start_line: int | None
    end_line: int | None
    content_sha256: str | None
    props: dict[str, Any]


@dataclass
class EdgeRow:
    id: int
    repo_id: str
    src_id: int
    dst_id: int
    kind: str
    props: dict[str, Any]


class GraphStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def upsert_node(
        self,
        repo_id: str,
        kind: str,
        stable_key: str,
        path: str | None = None,
        name: str | None = None,
        language: str | None = None,
        start_line: int | None = None,
        end_line: int | None = None,
        content_sha256: str | None = None,
        props: dict[str, Any] | None = None,
    ) -> int:
        props_json = json.dumps(props or {})
        cur = self._conn.execute(
            """
            INSERT INTO nodes (repo_id, kind, stable_key, path, name, language, start_line, end_line, content_sha256, props)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(repo_id, stable_key) DO UPDATE SET
              kind=excluded.kind,
              path=excluded.path,
              name=excluded.name,
              language=excluded.language,
              start_line=excluded.start_line,
              end_line=excluded.end_line,
              content_sha256=excluded.content_sha256,
              props=excluded.props
            RETURNING id
            """,
            (
                repo_id,
                kind,
                stable_key,
                path,
                name,
                language,
                start_line,
                end_line,
                content_sha256,
                props_json,
            ),
        )
        row = cur.fetchone()
        assert row
        self._conn.commit()
        return int(row[0])

    def add_edge(
        self,
        repo_id: str,
        src_id: int,
        dst_id: int,
        kind: str,
        props: dict[str, Any] | None = None,
    ) -> int:
        props_json = json.dumps(props or {})
        self._conn.execute(
            """
            INSERT OR IGNORE INTO edges (repo_id, src_id, dst_id, kind, props)
            VALUES (?,?,?,?,?)
            """,
            (repo_id, src_id, dst_id, kind, props_json),
        )
        cur = self._conn.execute(
            "SELECT id FROM edges WHERE repo_id=? AND src_id=? AND dst_id=? AND kind=?",
            (repo_id, src_id, dst_id, kind),
        )
        existing = cur.fetchone()
        self._conn.commit()
        return int(existing[0]) if existing else 0

    def delete_nodes_for_path(self, repo_id: str, path: str) -> list[int]:
        """Remove all nodes tied to a repo-relative file path; return deleted node ids."""
        cur = self._conn.execute(
            "SELECT id FROM nodes WHERE repo_id=? AND path=?",
            (repo_id, path),
        )
        ids = [int(r[0]) for r in cur.fetchall()]
        for nid in ids:
            self._conn.execute("DELETE FROM edges WHERE src_id=? OR dst_id=?", (nid, nid))
            self._conn.execute("DELETE FROM nodes WHERE id=?", (nid,))
        self._conn.commit()
        return ids

    def delete_nodes_by_paths(self, repo_id: str, paths: Iterable[str]) -> list[int]:
        deleted: list[int] = []
        for p in paths:
            deleted.extend(self.delete_nodes_for_path(repo_id, p))
        return deleted

    def get_node_by_stable_key(self, repo_id: str, stable_key: str) -> NodeRow | None:
        cur = self._conn.execute(
            "SELECT id, repo_id, kind, stable_key, path, name, language, start_line, end_line, content_sha256, props FROM nodes WHERE repo_id=? AND stable_key=?",
            (repo_id, stable_key),
        )
        row = cur.fetchone()
        if not row:
            return None
        return self._row_to_node(row)

    def get_node_by_id(self, node_id: int) -> NodeRow | None:
        cur = self._conn.execute(
            "SELECT id, repo_id, kind, stable_key, path, name, language, start_line, end_line, content_sha256, props FROM nodes WHERE id=?",
            (node_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        return self._row_to_node(row)

    def neighbors(
        self, node_id: int, direction: str = "out", edge_kinds: list[str] | None = None
    ) -> list[NodeRow]:
        if direction == "out":
            sql = "SELECT n.* FROM edges e JOIN nodes n ON n.id=e.dst_id WHERE e.src_id=?"
            params: list[Any] = [node_id]
        else:
            sql = "SELECT n.* FROM edges e JOIN nodes n ON n.id=e.src_id WHERE e.dst_id=?"
            params = [node_id]
        if edge_kinds:
            sql += f" AND e.kind IN ({','.join('?' for _ in edge_kinds)})"
            params.extend(edge_kinds)
        cur = self._conn.execute(sql, params)
        return [self._row_to_node(r) for r in cur.fetchall()]

    def callers(self, symbol_node_id: int, depth: int = 1) -> list[NodeRow]:
        seen: set[int] = set()
        frontier = [symbol_node_id]
        out: list[NodeRow] = []
        for _ in range(depth):
            next_frontier: list[int] = []
            for nid in frontier:
                for n in self.neighbors(nid, direction="in", edge_kinds=["calls", "references"]):
                    if n.id in seen:
                        continue
                    seen.add(n.id)
                    out.append(n)
                    next_frontier.append(n.id)
            frontier = next_frontier
        return out

    def callees(self, symbol_node_id: int, depth: int = 1) -> list[NodeRow]:
        seen: set[int] = set()
        frontier = [symbol_node_id]
        out: list[NodeRow] = []
        for _ in range(depth):
            next_frontier: list[int] = []
            for nid in frontier:
                for n in self.neighbors(nid, direction="out", edge_kinds=["calls"]):
                    if n.id in seen:
                        continue
                    seen.add(n.id)
                    out.append(n)
                    next_frontier.append(n.id)
            frontier = next_frontier
        return out

    def list_nodes_by_path(self, repo_id: str, path: str) -> list[NodeRow]:
        cur = self._conn.execute(
            "SELECT id, repo_id, kind, stable_key, path, name, language, start_line, end_line, content_sha256, props FROM nodes WHERE repo_id=? AND path=? ORDER BY kind, start_line",
            (repo_id, path),
        )
        return [self._row_to_node(r) for r in cur.fetchall()]

    def search_symbols_name(self, repo_id: str, pattern: str, limit: int = 50) -> list[NodeRow]:
        cur = self._conn.execute(
            """
            SELECT id, repo_id, kind, stable_key, path, name, language, start_line, end_line, content_sha256, props
            FROM nodes WHERE repo_id=? AND kind='symbol' AND name LIKE ?
            LIMIT ?
            """,
            (repo_id, f"%{pattern}%", limit),
        )
        return [self._row_to_node(r) for r in cur.fetchall()]

    def walk_neighbors(
        self,
        start_ids: list[int],
        direction: str = "out",
        edge_kinds: list[str] | None = None,
        max_depth: int = 3,
        limit: int = 400,
    ) -> list[NodeRow]:
        """Breadth-first expansion for flow / impact sketches."""
        seen: set[int] = set(start_ids)
        frontier = list(start_ids)
        out: list[NodeRow] = []
        kinds = edge_kinds or ["calls", "imports", "contains", "defines", "references"]
        depth = 0
        while frontier and depth < max_depth and len(out) < limit:
            next_frontier: list[int] = []
            for nid in frontier:
                for nb in self.neighbors(nid, direction=direction, edge_kinds=kinds):
                    if nb.id in seen:
                        continue
                    seen.add(nb.id)
                    out.append(nb)
                    next_frontier.append(nb.id)
                    if len(out) >= limit:
                        return out
            frontier = next_frontier
            depth += 1
        return out

    @staticmethod
    def _row_to_node(row: tuple[Any, ...]) -> NodeRow:
        # nodes columns: id, repo_id, kind, stable_key, path, name, language, start_line, end_line, content_sha256, props
        props = json.loads(row[10]) if row[10] else {}
        return NodeRow(
            id=int(row[0]),
            repo_id=str(row[1]),
            kind=str(row[2]),
            stable_key=str(row[3]),
            path=row[4],
            name=row[5],
            language=row[6],
            start_line=row[7],
            end_line=row[8],
            content_sha256=row[9],
            props=props,
        )
