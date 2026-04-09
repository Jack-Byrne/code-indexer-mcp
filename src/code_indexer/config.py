from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class IndexerConfig:
    """Resolved config for one index run (also written to artifact dir)."""

    repo_root: Path
    artifact_dir: str = ".code-indexer"
    embedding_provider: str = "api"  # api | local
    embedding_model: str = "text-embedding-3-small"
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    llm_enabled: bool = False
    llm_model: str = "gpt-4o-mini"
    llm_base_url: str = ""
    llm_api_key: str = ""
    extra_ignore_globs: list[str] = field(default_factory=list)
    max_file_bytes: int = 2_000_000
    chunk_max_chars: int = 12000

    def embedding_model_id(self) -> str:
        return f"{self.embedding_provider}:{self.embedding_model}"

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["repo_root"] = str(self.repo_root.resolve())
        return d

    @classmethod
    def from_env_and_cli(
        cls,
        repo_root: Path,
        artifact_dir: str = ".code-indexer",
        embedding_provider: str | None = None,
        embedding_model: str | None = None,
        embedding_base_url: str | None = None,
        llm: bool = False,
        llm_model: str | None = None,
        llm_base_url: str | None = None,
        extra_ignore: list[str] | None = None,
    ) -> IndexerConfig:
        ep = embedding_provider or os.environ.get("CODE_INDEXER_EMBEDDING_PROVIDER", "api")
        em = embedding_model or os.environ.get("CODE_INDEXER_EMBEDDING_MODEL", "text-embedding-3-small")
        ebu = embedding_base_url or os.environ.get("OPENAI_BASE_URL", "") or os.environ.get(
            "CODE_INDEXER_EMBEDDING_BASE_URL", ""
        )
        ekey = os.environ.get("OPENAI_API_KEY", "") or os.environ.get("CODE_INDEXER_EMBEDDING_API_KEY", "")

        lbu = llm_base_url or os.environ.get("OPENAI_BASE_URL", "") or os.environ.get(
            "CODE_INDEXER_LLM_BASE_URL", ""
        )
        lkey = os.environ.get("OPENAI_API_KEY", "") or os.environ.get("CODE_INDEXER_LLM_API_KEY", "")

        return cls(
            repo_root=repo_root.resolve(),
            artifact_dir=artifact_dir,
            embedding_provider=ep,
            embedding_model=em,
            embedding_base_url=ebu,
            embedding_api_key=ekey,
            llm_enabled=llm,
            llm_model=llm_model or os.environ.get("CODE_INDEXER_LLM_MODEL", "gpt-4o-mini"),
            llm_base_url=lbu,
            llm_api_key=lkey,
            extra_ignore_globs=list(extra_ignore or []),
        )


def write_config_snapshot(artifact: Path, cfg: IndexerConfig) -> None:
    artifact.mkdir(parents=True, exist_ok=True)
    p = artifact / "config.json"
    data = cfg.to_json()
    for k in ("embedding_api_key", "llm_api_key"):
        if data.get(k):
            data[k] = "***redacted***"
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")


def read_config_snapshot(artifact: Path) -> dict[str, Any] | None:
    p = artifact / "config.json"
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def load_runtime_config(repo_root: Path, artifact_dir: str = ".code-indexer") -> IndexerConfig:
    """Prefer last written snapshot under artifact dir; fall back to env/defaults."""
    art = (repo_root / artifact_dir).resolve()
    snap = read_config_snapshot(art)
    if snap:
        def _key(val: str | None) -> str:
            if not val or val == "***redacted***":
                return ""
            return str(val)

        return IndexerConfig(
            repo_root=Path(snap["repo_root"]),
            artifact_dir=str(snap.get("artifact_dir", artifact_dir)),
            embedding_provider=str(snap.get("embedding_provider", "api")),
            embedding_model=str(snap.get("embedding_model", "text-embedding-3-small")),
            embedding_base_url=str(snap.get("embedding_base_url", "")),
            embedding_api_key=_key(snap.get("embedding_api_key")),
            llm_enabled=bool(snap.get("llm_enabled", False)),
            llm_model=str(snap.get("llm_model", "gpt-4o-mini")),
            llm_base_url=str(snap.get("llm_base_url", "")),
            llm_api_key=_key(snap.get("llm_api_key")),
            extra_ignore_globs=list(snap.get("extra_ignore_globs", [])),
            max_file_bytes=int(snap.get("max_file_bytes", 2_000_000)),
            chunk_max_chars=int(snap.get("chunk_max_chars", 12000)),
        )
    return IndexerConfig.from_env_and_cli(repo_root, artifact_dir=artifact_dir)
