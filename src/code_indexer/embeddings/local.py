from __future__ import annotations

from code_indexer.embeddings.base import EmbeddingProvider


class LocalSentenceTransformerEmbeddings(EmbeddingProvider):
    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as e:
            raise ImportError(
                "local embeddings require sentence-transformers; pip install code-indexer[local-embed]"
            ) from e
        self._model = SentenceTransformer(model_name)
        self._model_name = model_name

    def model_id(self) -> str:
        return f"local:{self._model_name}"

    def embedding_dim(self) -> int:
        return int(self._model.get_sentence_embedding_dimension())

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        emb = self._model.encode(texts, convert_to_numpy=True, show_progress_bar=False)
        return [row.tolist() for row in emb]
