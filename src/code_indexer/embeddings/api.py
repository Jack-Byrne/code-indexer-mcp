from __future__ import annotations

import httpx

from code_indexer.embeddings.base import EmbeddingProvider


class OpenAICompatibleEmbeddings(EmbeddingProvider):
    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str | None = None,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")
        self._dim: int | None = None

    def model_id(self) -> str:
        return f"api:{self.model}"

    def embedding_dim(self) -> int:
        if self._dim is None:
            v = self.embed_texts(["probe"])[0]
            self._dim = len(v)
        return self._dim

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        out: list[list[float]] = []
        batch = 64
        with httpx.Client(timeout=120.0) as client:
            for i in range(0, len(texts), batch):
                chunk = texts[i : i + batch]
                r = client.post(
                    f"{self.base_url}/embeddings",
                    headers=headers,
                    json={"model": self.model, "input": chunk},
                )
                r.raise_for_status()
                data = r.json()["data"]
                by_idx = {item["index"]: item["embedding"] for item in data}
                out.extend(by_idx[j] for j in range(len(chunk)))
        return out
