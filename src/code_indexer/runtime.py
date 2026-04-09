from __future__ import annotations

import os
from pathlib import Path

from code_indexer.config import IndexerConfig, load_runtime_config
from code_indexer.embeddings.factory import make_embedding_provider
from code_indexer.graph.store import GraphStore
from code_indexer.paths import artifact_root, chroma_path, graph_db_path, stable_repo_id
from code_indexer.vector.chroma_store import ChromaIndex


class IndexRuntime:
    """Shared graph + vector clients for CLI search / MCP (read-heavy)."""

    def __init__(self, cfg: IndexerConfig) -> None:
        self.cfg = cfg
        self.repo_id = stable_repo_id(cfg.repo_root)
        self.art = artifact_root(cfg.repo_root, cfg.artifact_dir)
        self.graph = GraphStore(graph_db_path(self.art))
        self.embedder = make_embedding_provider(cfg)
        self.chroma = ChromaIndex(chroma_path(self.art), self.repo_id, cfg.embedding_model_id())

    def close(self) -> None:
        self.graph.close()

    @classmethod
    def from_root(cls, repo_root: Path, artifact_dir: str = ".code-indexer") -> IndexRuntime:
        cfg = load_runtime_config(repo_root.resolve(), artifact_dir=artifact_dir)
        if not cfg.embedding_api_key:
            cfg.embedding_api_key = os.environ.get("OPENAI_API_KEY", "") or os.environ.get(
                "CODE_INDEXER_EMBEDDING_API_KEY", ""
            )
        if not cfg.llm_api_key:
            cfg.llm_api_key = os.environ.get("OPENAI_API_KEY", "") or os.environ.get(
                "CODE_INDEXER_LLM_API_KEY", ""
            )
        return cls(cfg)
