from __future__ import annotations

from code_indexer.config import IndexerConfig
from code_indexer.embeddings.api import OpenAICompatibleEmbeddings
from code_indexer.embeddings.base import EmbeddingProvider
from code_indexer.embeddings.local import LocalSentenceTransformerEmbeddings


def make_embedding_provider(cfg: IndexerConfig) -> EmbeddingProvider:
    if cfg.embedding_provider == "local":
        return LocalSentenceTransformerEmbeddings(cfg.embedding_model)
    if cfg.embedding_provider == "api":
        if not cfg.embedding_api_key:
            raise SystemExit(
                "API embeddings require OPENAI_API_KEY (or CODE_INDEXER_EMBEDDING_API_KEY)."
            )
        return OpenAICompatibleEmbeddings(
            model=cfg.embedding_model,
            api_key=cfg.embedding_api_key,
            base_url=cfg.embedding_base_url or None,
        )
    raise SystemExit(f"Unknown embedding_provider: {cfg.embedding_provider}")
