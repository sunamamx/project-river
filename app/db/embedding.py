"""Async HTTP client for local bge-m3 Embedding service (:8083)."""

import time

import httpx

from app.core.config import Settings
from app.core.schemas import DependencyStatus


class EmbeddingClient:
    """Calls OpenAI-compatible /v1/embeddings endpoint served by llama-emb-igpu (bge-m3)."""

    def __init__(self, settings: Settings, http_client: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self._base_url = settings.embedding_base_url.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._settings.embedding_timeout_seconds,
            )
        return self._client

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts and verify the returned vector dimension."""
        if not texts:
            return []

        resp = await self.client.post(
            "/v1/embeddings",
            json={"model": self._settings.embedding_model, "input": texts},
        )
        resp.raise_for_status()
        payload = resp.json()
        data = sorted(payload.get("data", []), key=lambda item: item.get("index", 0))
        vectors: list[list[float]] = [item["embedding"] for item in data]

        if len(vectors) != len(texts):
            raise ValueError(
                f"Embedding count mismatch: expected {len(texts)}, got {len(vectors)}"
            )
        expected_dim = self._settings.embedding_dim
        for vec in vectors:
            if len(vec) != expected_dim:
                raise ValueError(
                    f"Embedding dimension mismatch: expected {expected_dim}, got {len(vec)}"
                )
        return vectors

    async def embed_one(self, text: str) -> list[float]:
        vectors = await self.embed_texts([text])
        return vectors[0]

    async def health_check(self) -> DependencyStatus:
        start = time.perf_counter()
        try:
            resp = await self.client.get("/health", timeout=5.0)
            if resp.status_code == 404:
                resp = await self.client.get("/v1/models", timeout=5.0)
            resp.raise_for_status()
            latency = round((time.perf_counter() - start) * 1000, 2)
            return DependencyStatus(
                status="ok",
                latency_ms=latency,
                meta={
                    "model": self._settings.embedding_model,
                    "dim": self._settings.embedding_dim,
                },
            )
        except Exception as exc:
            latency = round((time.perf_counter() - start) * 1000, 2)
            return DependencyStatus(
                status="error",
                latency_ms=latency,
                detail=f"{type(exc).__name__}: {exc}",
            )

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
