"""Milvus v2.6.7 vector store client wrapper (async-safe via asyncio.to_thread)."""

import asyncio
import threading
import time
from typing import Any

from app.core.config import Settings
from app.core.schemas import DependencyStatus
from app.services.kb.chunker import truncate_utf8_bytes

KB_OUTPUT_FIELDS = [
    "chunk_id",
    "shop_id",
    "doc_id",
    "version",
    "doc_type",
    "title",
    "content",
    "metadata_json",
]

QA_OUTPUT_FIELDS = [
    "qa_id",
    "shop_id",
    "intent",
    "question",
    "answer",
    "source_ticket_id",
]


def _escape_milvus_str(value: str) -> str:
    """Escape backslashes and double quotes for safe Milvus filter expressions."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _build_shop_filter(shop_id: str | None, include_global: bool = True) -> str | None:
    if not shop_id:
        return None
    escaped = _escape_milvus_str(shop_id)
    if include_global and shop_id != "GLOBAL":
        return f'shop_id in ["{escaped}", "GLOBAL"]'
    return f'shop_id == "{escaped}"'


def _normalize_hits(raw_results: list[list[dict[str, Any]]], source: str) -> list[dict[str, Any]]:
    """Flatten MilvusClient.search results into uniform dicts with score + entity fields."""
    if not raw_results:
        return []
    hits: list[dict[str, Any]] = []
    for item in raw_results[0]:
        entity = dict(item.get("entity") or {})
        score = float(item.get("distance", 0.0))
        hit = {
            "id": item.get("id"),
            "score": round(score, 6),
            "source": source,
            **entity,
        }
        hits.append(hit)
    return hits


class MilvusStore:
    """Lazy-initialized Milvus client with thread-safe init, schema setup, and async wrappers."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: Any | None = None
        self._lock = threading.Lock()

    def _get_or_create_client(self) -> Any:
        if self._client is None:
            with self._lock:
                if self._client is None:
                    from pymilvus import MilvusClient

                    kwargs: dict[str, Any] = {
                        "uri": self._settings.milvus_uri,
                        "timeout": 10.0,
                    }
                    if self._settings.milvus_token.strip():
                        kwargs["token"] = self._settings.milvus_token.strip()
                    self._client = MilvusClient(**kwargs)
        return self._client

    async def list_collections(self) -> list[str]:
        def _run() -> list[str]:
            client = self._get_or_create_client()
            return list(client.list_collections())

        return await asyncio.to_thread(_run)

    async def ensure_collections(self) -> dict[str, str]:
        """Idempotently create and load ecom_kb_chunks and ecom_qa_memory."""
        kb_name = self._settings.milvus_kb_collection
        qa_name = self._settings.milvus_qa_collection
        dim = self._settings.embedding_dim

        def _run() -> dict[str, str]:
            from pymilvus import DataType

            client = self._get_or_create_client()
            status: dict[str, str] = {}

            if not client.has_collection(kb_name):
                kb_schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
                kb_schema.add_field("chunk_id", DataType.VARCHAR, is_primary=True, max_length=96)
                kb_schema.add_field("shop_id", DataType.VARCHAR, max_length=32)
                kb_schema.add_field("doc_id", DataType.VARCHAR, max_length=64)
                kb_schema.add_field("version", DataType.INT64)
                kb_schema.add_field("doc_type", DataType.VARCHAR, max_length=24)
                kb_schema.add_field("title", DataType.VARCHAR, max_length=256)
                kb_schema.add_field("content", DataType.VARCHAR, max_length=2048)
                kb_schema.add_field("metadata_json", DataType.VARCHAR, max_length=1024)
                kb_schema.add_field("embedding", DataType.FLOAT_VECTOR, dim=dim)

                kb_index = client.prepare_index_params()
                kb_index.add_index(
                    field_name="embedding",
                    index_type="HNSW",
                    metric_type="COSINE",
                    params={"M": 16, "efConstruction": 200},
                )
                client.create_collection(
                    collection_name=kb_name,
                    schema=kb_schema,
                    index_params=kb_index,
                )
                status[kb_name] = "created"
            else:
                status[kb_name] = "exists"
            client.load_collection(kb_name)

            if not client.has_collection(qa_name):
                qa_schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
                qa_schema.add_field("qa_id", DataType.VARCHAR, is_primary=True, max_length=64)
                qa_schema.add_field("shop_id", DataType.VARCHAR, max_length=32)
                qa_schema.add_field("intent", DataType.VARCHAR, max_length=32)
                qa_schema.add_field("question", DataType.VARCHAR, max_length=1024)
                qa_schema.add_field("answer", DataType.VARCHAR, max_length=2048)
                qa_schema.add_field("source_ticket_id", DataType.VARCHAR, max_length=64)
                qa_schema.add_field("embedding", DataType.FLOAT_VECTOR, dim=dim)

                qa_index = client.prepare_index_params()
                qa_index.add_index(
                    field_name="embedding",
                    index_type="HNSW",
                    metric_type="COSINE",
                    params={"M": 16, "efConstruction": 200},
                )
                client.create_collection(
                    collection_name=qa_name,
                    schema=qa_schema,
                    index_params=qa_index,
                )
                status[qa_name] = "created"
            else:
                status[qa_name] = "exists"
            client.load_collection(qa_name)

            return status

        return await asyncio.to_thread(_run)

    async def insert_kb_chunks(self, rows: list[dict[str, Any]]) -> int:
        """Insert a batch of chunk records into ecom_kb_chunks."""
        if not rows:
            return 0
        collection = self._settings.milvus_kb_collection

        def _run() -> int:
            client = self._get_or_create_client()
            client.insert(collection_name=collection, data=rows)
            return len(rows)

        return await asyncio.to_thread(_run)

    async def delete_kb_chunks_by_filter(self, filter_expr: str) -> None:
        """Delete chunks matching a Milvus scalar filter expression."""
        collection = self._settings.milvus_kb_collection

        def _run() -> None:
            client = self._get_or_create_client()
            client.delete(collection_name=collection, filter=filter_expr)

        await asyncio.to_thread(_run)

    async def delete_old_doc_versions(self, doc_id: str, keep_version: int) -> None:
        """Delete older chunk versions of a document after new version is inserted."""
        escaped = _escape_milvus_str(doc_id)
        expr = f'doc_id == "{escaped}" and version < {int(keep_version)}'
        await self.delete_kb_chunks_by_filter(expr)

    async def delete_doc_chunks(self, doc_id: str) -> None:
        """Delete all chunks belonging to a document."""
        escaped = _escape_milvus_str(doc_id)
        await self.delete_kb_chunks_by_filter(f'doc_id == "{escaped}"')

    async def search_kb_chunks(
        self,
        query_vector: list[float],
        shop_id: str | None = None,
        top_k: int = 5,
        doc_types: list[str] | None = None,
        include_global: bool = True,
    ) -> list[dict[str, Any]]:
        """Search ecom_kb_chunks with COSINE similarity and shop/doc_type filters."""
        collection = self._settings.milvus_kb_collection
        clauses: list[str] = []
        shop_clause = _build_shop_filter(shop_id, include_global=include_global)
        if shop_clause:
            clauses.append(shop_clause)
        if doc_types:
            escaped_types = ", ".join(f'"{_escape_milvus_str(dt)}"' for dt in doc_types)
            clauses.append(f"doc_type in [{escaped_types}]")
        filter_expr = " and ".join(clauses)

        def _run() -> list[dict[str, Any]]:
            client = self._get_or_create_client()
            kwargs: dict[str, Any] = {
                "collection_name": collection,
                "data": [query_vector],
                "limit": top_k,
                "output_fields": KB_OUTPUT_FIELDS,
                "search_params": {"metric_type": "COSINE", "params": {"ef": 64}},
            }
            if filter_expr:
                kwargs["filter"] = filter_expr
            raw = client.search(**kwargs)
            return _normalize_hits(raw, source="kb")

        return await asyncio.to_thread(_run)

    async def search_qa_memory(
        self,
        query_vector: list[float],
        shop_id: str | None = None,
        top_k: int = 2,
        include_global: bool = True,
    ) -> list[dict[str, Any]]:
        """Search ecom_qa_memory for previously promoted human Q&A pairs."""
        collection = self._settings.milvus_qa_collection
        filter_expr = _build_shop_filter(shop_id, include_global=include_global) or ""

        def _run() -> list[dict[str, Any]]:
            client = self._get_or_create_client()
            kwargs: dict[str, Any] = {
                "collection_name": collection,
                "data": [query_vector],
                "limit": top_k,
                "output_fields": QA_OUTPUT_FIELDS,
                "search_params": {"metric_type": "COSINE", "params": {"ef": 64}},
            }
            if filter_expr:
                kwargs["filter"] = filter_expr
            raw = client.search(**kwargs)
            return _normalize_hits(raw, source="qa_memory")

        return await asyncio.to_thread(_run)

    async def upsert_qa_memory(
        self,
        row: dict[str, Any],
        dedup_threshold: float = 0.92,
    ) -> dict[str, Any]:
        """Upsert a Q&A pair into ecom_qa_memory with semantic deduplication (>= 0.92)."""
        collection = self._settings.milvus_qa_collection
        shop_id = str(row["shop_id"])
        existing = await self.search_qa_memory(
            query_vector=row["embedding"],
            shop_id=shop_id,
            top_k=1,
            include_global=False,
        )
        action = "inserted"
        target_row = dict(row)
        if existing and existing[0]["score"] >= dedup_threshold:
            target_row["qa_id"] = str(existing[0].get("qa_id") or existing[0]["id"])
            action = "dedup_updated"

        # Enforce Milvus VARCHAR UTF-8 byte limits before upsert
        target_row["qa_id"] = truncate_utf8_bytes(str(target_row["qa_id"]), 64)
        target_row["shop_id"] = truncate_utf8_bytes(str(target_row["shop_id"]), 32)
        target_row["intent"] = truncate_utf8_bytes(str(target_row.get("intent", "")), 32)
        target_row["question"] = truncate_utf8_bytes(
            str(target_row.get("question", "")), 1020, suffix="..."
        )
        target_row["answer"] = truncate_utf8_bytes(
            str(target_row.get("answer", "")), 2040, suffix="..."
        )
        target_row["source_ticket_id"] = truncate_utf8_bytes(
            str(target_row.get("source_ticket_id", "")), 64
        )

        def _run() -> None:
            client = self._get_or_create_client()
            client.upsert(collection_name=collection, data=[target_row])

        await asyncio.to_thread(_run)
        return {"action": action, "qa_id": target_row["qa_id"]}

    async def health_check(self, timeout: float = 5.0) -> DependencyStatus:
        start = time.perf_counter()
        try:
            collections = await asyncio.wait_for(self.list_collections(), timeout=timeout)
            latency = round((time.perf_counter() - start) * 1000, 2)
            expected = [
                self._settings.milvus_kb_collection,
                self._settings.milvus_qa_collection,
            ]
            return DependencyStatus(
                status="ok",
                latency_ms=latency,
                meta={
                    "collections_count": len(collections),
                    "expected_collections": {name: name in collections for name in expected},
                },
            )
        except Exception as exc:
            latency = round((time.perf_counter() - start) * 1000, 2)
            with self._lock:
                self._client = None
            return DependencyStatus(
                status="error",
                latency_ms=latency,
                detail=f"{type(exc).__name__}: {exc}",
            )

    async def close(self) -> None:
        with self._lock:
            client = self._client
            self._client = None
        if client is not None:
            try:
                await asyncio.to_thread(client.close)
            except Exception:
                pass
