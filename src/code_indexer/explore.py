from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from code_indexer.config import read_config_snapshot
from code_indexer.paths import (
    artifact_root,
    chroma_path,
    config_path,
    graph_db_path,
    llm_cache_path,
    manifest_path,
    stable_repo_id,
)
from code_indexer.vector.chroma_store import ChromaIndex


def _open_graph_ro(db_path: Path) -> sqlite3.Connection:
    if not db_path.is_file():
        raise FileNotFoundError(f"Graph database not found: {db_path}")
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)


def graph_stats(conn: sqlite3.Connection, repo_id: str) -> dict[str, Any]:
    cur = conn.execute(
        "SELECT kind, COUNT(*) FROM nodes WHERE repo_id=? GROUP BY kind ORDER BY kind",
        (repo_id,),
    )
    nodes_by_kind = {row[0]: row[1] for row in cur.fetchall()}
    cur = conn.execute(
        "SELECT kind, COUNT(*) FROM edges WHERE repo_id=? GROUP BY kind ORDER BY kind",
        (repo_id,),
    )
    edges_by_kind = {row[0]: row[1] for row in cur.fetchall()}
    cur = conn.execute("SELECT COUNT(*) FROM nodes WHERE repo_id=?", (repo_id,))
    total_nodes = cur.fetchone()[0]
    cur = conn.execute("SELECT COUNT(*) FROM edges WHERE repo_id=?", (repo_id,))
    total_edges = cur.fetchone()[0]
    return {
        "nodes_by_kind": nodes_by_kind,
        "edges_by_kind": edges_by_kind,
        "total_nodes": total_nodes,
        "total_edges": total_edges,
    }


def sample_nodes(
    conn: sqlite3.Connection,
    repo_id: str,
    limit: int = 30,
    kind: str | None = None,
) -> list[dict[str, Any]]:
    if kind:
        cur = conn.execute(
            """
            SELECT id, kind, stable_key, path, name, language, start_line, end_line, substr(props,1,200)
            FROM nodes WHERE repo_id=? AND kind=? ORDER BY path, start_line LIMIT ?
            """,
            (repo_id, kind, limit),
        )
    else:
        cur = conn.execute(
            """
            SELECT id, kind, stable_key, path, name, language, start_line, end_line, substr(props,1,200)
            FROM nodes WHERE repo_id=?
            ORDER BY
              CASE kind WHEN 'file' THEN 0 WHEN 'module' THEN 1 WHEN 'symbol' THEN 2 WHEN 'chunk' THEN 3 ELSE 4 END,
              path,
              start_line
            LIMIT ?
            """,
            (repo_id, limit),
        )
    rows = []
    for r in cur.fetchall():
        rows.append(
            {
                "id": r[0],
                "kind": r[1],
                "stable_key": r[2],
                "path": r[3],
                "name": r[4],
                "language": r[5],
                "start_line": r[6],
                "end_line": r[7],
                "props_preview": r[8],
            }
        )
    return rows


def sample_edges(
    conn: sqlite3.Connection,
    repo_id: str,
    limit: int = 40,
) -> list[dict[str, Any]]:
    cur = conn.execute(
        """
        SELECT e.id, e.kind, e.src_id, e.dst_id, sn.name as src_name, dn.name as dst_name, sn.path as src_path, dn.path as dst_path
        FROM edges e
        JOIN nodes sn ON sn.id = e.src_id
        JOIN nodes dn ON dn.id = e.dst_id
        WHERE e.repo_id=?
        ORDER BY e.id
        LIMIT ?
        """,
        (repo_id, limit),
    )
    out = []
    for r in cur.fetchall():
        out.append(
            {
                "id": r[0],
                "kind": r[1],
                "src_id": r[2],
                "dst_id": r[3],
                "src_name": r[4],
                "dst_name": r[5],
                "src_path": r[6],
                "dst_path": r[7],
            }
        )
    return out


def export_graph_json(conn: sqlite3.Connection, repo_id: str) -> dict[str, Any]:
    cur = conn.execute(
        """
        SELECT id, kind, stable_key, path, name, language, start_line, end_line, content_sha256, props
        FROM nodes WHERE repo_id=?
        """,
        (repo_id,),
    )
    nodes = []
    for row in cur.fetchall():
        props = json.loads(row[9]) if row[9] else {}
        nodes.append(
            {
                "id": row[0],
                "kind": row[1],
                "stable_key": row[2],
                "path": row[3],
                "name": row[4],
                "language": row[5],
                "start_line": row[6],
                "end_line": row[7],
                "content_sha256": row[8],
                "props": props,
            }
        )
    cur = conn.execute(
        "SELECT id, src_id, dst_id, kind, props FROM edges WHERE repo_id=?",
        (repo_id,),
    )
    edges = []
    for row in cur.fetchall():
        props = json.loads(row[4]) if row[4] else {}
        edges.append(
            {"id": row[0], "src_id": row[1], "dst_id": row[2], "kind": row[3], "props": props}
        )
    return {"nodes": nodes, "edges": edges}


def chroma_summary(
    persist_dir: Path,
    repo_id: str,
    embedding_model_id: str,
) -> dict[str, Any]:
    if not persist_dir.is_dir():
        return {"error": "chroma directory missing", "path": str(persist_dir)}
    idx = ChromaIndex(persist_dir, repo_id, embedding_model_id)
    col = idx.collection
    n = col.count()
    peek = col.peek(limit=min(5, n)) if n else None
    return {
        "persist_path": str(persist_dir),
        "collection_name": idx.collection_name(),
        "embedding_model_id": embedding_model_id,
        "document_count": n,
        "peek": peek,
    }


def build_report(
    repo_root: Path,
    artifact_dir: str,
    sample_limit: int = 25,
    edge_sample_limit: int = 40,
) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    art = artifact_root(repo_root, artifact_dir)
    repo_id = stable_repo_id(repo_root)
    snap = read_config_snapshot(art)
    embedding_model_id = "api:text-embedding-3-small"
    if snap:
        ep = str(snap.get("embedding_provider", "api"))
        em = str(snap.get("embedding_model", "text-embedding-3-small"))
        embedding_model_id = f"{ep}:{em}"

    report: dict[str, Any] = {
        "repo_root": str(repo_root),
        "repo_id": repo_id,
        "artifact_dir": str(art),
        "paths": {
            "graph_sqlite": str(graph_db_path(art)),
            "chroma": str(chroma_path(art)),
            "manifest": str(manifest_path(art)),
            "config": str(config_path(art)),
            "llm_cache": str(llm_cache_path(art)),
        },
        "config_snapshot": snap,
    }

    db_path = graph_db_path(art)
    try:
        conn = _open_graph_ro(db_path)
    except FileNotFoundError as e:
        report["error"] = str(e)
        return report
    try:
        report["graph"] = graph_stats(conn, repo_id)
        report["sample_nodes"] = sample_nodes(conn, repo_id, limit=sample_limit)
        report["sample_edges"] = sample_edges(conn, repo_id, limit=edge_sample_limit)
    finally:
        conn.close()

    report["chroma"] = chroma_summary(chroma_path(art), repo_id, embedding_model_id)

    return report


def export_full_graph(repo_root: Path, artifact_dir: str) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    art = artifact_root(repo_root, artifact_dir)
    repo_id = stable_repo_id(repo_root)
    conn = _open_graph_ro(graph_db_path(art))
    try:
        return export_graph_json(conn, repo_id)
    finally:
        conn.close()
