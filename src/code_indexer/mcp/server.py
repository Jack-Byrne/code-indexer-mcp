from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from code_indexer.index.indexer import Indexer
from code_indexer.index.manifest import load_manifest
from code_indexer.paths import artifact_root, manifest_path, stable_repo_id
from code_indexer.runtime import IndexRuntime

mcp = FastMCP(
    "code-indexer",
    instructions=(
        "Tools read a pre-built index under .code-indexer/. Run `code-indexer index -r ROOT` first. "
        "Set CODE_INDEXER_ROOT to the repo when launching the server."
    ),
)


def _root() -> Path:
    return Path(os.environ.get("CODE_INDEXER_ROOT", ".")).resolve()


def _artifact_dir() -> str:
    return os.environ.get("CODE_INDEXER_ARTIFACT", ".code-indexer")


def _rt() -> IndexRuntime:
    return IndexRuntime.from_root(_root(), artifact_dir=_artifact_dir())


def _node_json(n: Any) -> dict[str, Any]:
    return {
        "id": n.id,
        "kind": n.kind,
        "stable_key": n.stable_key,
        "path": n.path,
        "name": n.name,
        "language": n.language,
        "start_line": n.start_line,
        "end_line": n.end_line,
        "content_sha256": n.content_sha256,
        "props": n.props,
    }


@mcp.tool
def code_search(query: str, k: int = 10, tests_only: bool = False) -> str:
    """Semantic search over code chunks (Chroma)."""
    rt = _rt()
    try:
        qv = rt.embedder.embed_texts([query])
        where: dict[str, Any] | None = {"is_test_file": True} if tests_only else None
        res = rt.chroma.query(qv, n_results=k, where=where)
        return json.dumps(res, indent=2)
    finally:
        rt.close()


@mcp.tool
def get_symbol(stable_key: str) -> str:
    """Lookup a graph node by stable_key."""
    rt = _rt()
    try:
        rid = stable_repo_id(rt.cfg.repo_root)
        n = rt.graph.get_node_by_stable_key(rid, stable_key)
        if not n:
            return json.dumps({"error": "not_found", "stable_key": stable_key})
        return json.dumps(_node_json(n), indent=2)
    finally:
        rt.close()


@mcp.tool
def find_symbols(name_substring: str, limit: int = 30) -> str:
    """Find symbols by case-sensitive SQL LIKE pattern on name."""
    rt = _rt()
    try:
        rid = stable_repo_id(rt.cfg.repo_root)
        rows = rt.graph.search_symbols_name(rid, name_substring, limit=limit)
        return json.dumps([_node_json(n) for n in rows], indent=2)
    finally:
        rt.close()


@mcp.tool
def outline_file(path: str) -> str:
    """List indexed nodes for a repo-relative file path."""
    rt = _rt()
    try:
        rid = stable_repo_id(rt.cfg.repo_root)
        rows = rt.graph.list_nodes_by_path(rid, path)
        return json.dumps([_node_json(n) for n in rows], indent=2)
    finally:
        rt.close()


@mcp.tool
def outline_component(path: str) -> str:
    """Outline a component/module file (same data as outline_file; refine with TS/React parsers later)."""
    rt = _rt()
    try:
        rid = stable_repo_id(rt.cfg.repo_root)
        rows = rt.graph.list_nodes_by_path(rid, path)
        return json.dumps([_node_json(n) for n in rows], indent=2)
    finally:
        rt.close()


@mcp.tool
def get_callers(symbol_node_id: int, depth: int = 1) -> str:
    """List caller symbols up the call graph."""
    rt = _rt()
    try:
        rows = rt.graph.callers(symbol_node_id, depth=depth)
        return json.dumps([_node_json(n) for n in rows], indent=2)
    finally:
        rt.close()


@mcp.tool
def get_callees(symbol_node_id: int, depth: int = 1) -> str:
    """List callee symbols down the call graph."""
    rt = _rt()
    try:
        rows = rt.graph.callees(symbol_node_id, depth=depth)
        return json.dumps([_node_json(n) for n in rows], indent=2)
    finally:
        rt.close()


@mcp.tool
def trace_flow(seed_symbol_substring: str, max_depth: int = 3, limit: int = 80) -> str:
    """Expand a small neighborhood around symbols matching a substring (outgoing edges)."""
    rt = _rt()
    try:
        rid = stable_repo_id(rt.cfg.repo_root)
        seeds = rt.graph.search_symbols_name(rid, seed_symbol_substring, limit=5)
        if not seeds:
            return json.dumps({"seeds": [], "nodes": []})
        start_ids = [s.id for s in seeds]
        nodes = rt.graph.walk_neighbors(
            start_ids, direction="out", max_depth=max_depth, limit=limit
        )
        return json.dumps(
            {"seeds": [_node_json(s) for s in seeds], "nodes": [_node_json(n) for n in nodes]},
            indent=2,
        )
    finally:
        rt.close()


@mcp.tool
def similar_tests(query: str, k: int = 8) -> str:
    """Semantic search restricted to chunks from test files."""
    rt = _rt()
    try:
        qv = rt.embedder.embed_texts([query])
        res = rt.chroma.query(qv, n_results=k, where={"is_test_file": True})
        return json.dumps(res, indent=2)
    finally:
        rt.close()


@mcp.tool
def index_status() -> str:
    """Return manifest summary for the indexed repo."""
    root = _root()
    m = load_manifest(manifest_path(artifact_root(root, _artifact_dir())))
    return json.dumps(m.to_dict(), indent=2)


@mcp.tool
def index_refresh() -> str:
    """Run an incremental index for CODE_INDEXER_ROOT (may be slow)."""
    root = _root()
    rt = IndexRuntime.from_root(root, artifact_dir=_artifact_dir())
    cfg = rt.cfg
    rt.close()
    ix = Indexer(cfg)
    try:
        man = ix.index_incremental()
    finally:
        ix.close()
    return json.dumps(man.to_dict(), indent=2)


def run_mcp() -> None:
    mcp.run()