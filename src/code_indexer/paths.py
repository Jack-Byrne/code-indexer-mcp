from __future__ import annotations

import hashlib
from pathlib import Path


DEFAULT_ARTIFACT_DIR = ".code-indexer"


def artifact_root(repo_root: Path, artifact_dir: str = DEFAULT_ARTIFACT_DIR) -> Path:
    return (repo_root / artifact_dir).resolve()


def graph_db_path(root: Path) -> Path:
    return root / "graph.sqlite"


def chroma_path(root: Path) -> Path:
    return root / "chroma"


def manifest_path(root: Path) -> Path:
    return root / "manifest.json"


def config_path(root: Path) -> Path:
    return root / "config.json"


def llm_cache_path(root: Path) -> Path:
    return root / "llm_cache.sqlite"


def stable_repo_id(repo_root: Path) -> str:
    key = str(repo_root.resolve())
    return hashlib.sha256(key.encode()).hexdigest()[:16]
