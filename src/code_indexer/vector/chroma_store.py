from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import chromadb
from chromadb.api.models.Collection import Collection


def _safe_collection_name(repo_id: str, embedding_model_id: str) -> str:
    raw = f"{repo_id}__{embedding_model_id}"
    return re.sub(r"[^a-zA-Z0-9._-]", "_", raw)[:512]


class ChromaIndex:
    def __init__(self, persist_dir: Path, repo_id: str, embedding_model_id: str) -> None:
        persist_dir.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(persist_dir))
        self._name = _safe_collection_name(repo_id, embedding_model_id)
        self._collection = self._client.get_or_create_collection(
            name=self._name,
            metadata={"repo_id": repo_id, "embedding_model_id": embedding_model_id},
        )

    @property
    def collection(self) -> Collection:
        return self._collection

    def collection_name(self) -> str:
        return self._name

    def upsert_chunks(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        if not ids:
            return
        # Chroma requires metadata values to be str, int, float, bool
        clean: list[dict[str, Any]] = []
        for m in metadatas:
            c = {}
            for k, v in m.items():
                if v is None:
                    continue
                if isinstance(v, (str, int, float, bool)):
                    c[k] = v
                else:
                    c[k] = str(v)
            clean.append(c)
        self._collection.upsert(ids=ids, embeddings=embeddings, documents=documents, metadatas=clean)

    def delete_ids(self, ids: list[str]) -> None:
        if ids:
            self._collection.delete(ids=ids)

    def query(
        self,
        query_embeddings: list[list[float]],
        n_results: int = 10,
        where: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._collection.query(
            query_embeddings=query_embeddings,
            n_results=n_results,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
