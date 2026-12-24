"""PG <-> Milvus dual-write synchronization and hybrid KB search service."""

import asyncio
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.core.container import AppContainer
from app.db.models import KBDocument
from app.services.kb.chunker import (
    TextChunk,
    chunk_document,
    compute_content_hash,
    truncate_utf8_bytes,
)

logger = logging.getLogger(__name__)

_VERSION_LOCK = threading.Lock()
_LAST_VERSION = 0


def _next_version() -> int:
    """Return a strictly monotonic millisecond timestamp version."""
    global _LAST_VERSION
    now_ms = int(time.time() * 1000)
    with _VERSION_LOCK:
        _LAST_VERSION = max(now_ms, _LAST_VERSION + 1)
        return _LAST_VERSION


def _encode_metadata_json(meta: dict[str, Any], max_bytes: int = 1000) -> str:
    """Serialize metadata dict into valid JSON guaranteed within max_bytes UTF-8."""
    raw = json.dumps(meta, ensure_ascii=False)
    if len(raw.encode("utf-8")) <= max_bytes:
        return raw
    slim = {
        k: truncate_utf8_bytes(str(v), 120)
        for k, v in meta.items()
        if k
        in (
            "source_ref",
            "product_id",
            "sku_code",
            "category",
            "section",
            "file_name",
            "file_ext",
            "page_no",
            "page_count",
        )
    }
    raw_slim = json.dumps(slim, ensure_ascii=False)
    if len(raw_slim.encode("utf-8")) <= max_bytes:
        return raw_slim
    return json.dumps(
        {"section": truncate_utf8_bytes(str(meta.get("section", "")), 200)},
        ensure_ascii=False,
    )


@dataclass
class SyncResult:
    """Outcome of synchronizing a single KB document across PG and Milvus."""

    doc_id: str
    status: str  # synced | skipped | locked | failed | deleted
    chunk_count: int = 0
    version: int | None = None
    error: str | None = None


class KBSyncService:
    """Coordinates Redis lock, PG kb_documents state, bge-m3 embeddings, and Milvus versioning."""

    def __init__(self, container: AppContainer) -> None:
        self._container = container

    async def sync_document(
        self,
        *,
        doc_id: str,
        shop_id: str,
        doc_type: str,
        title: str,
        content: str,
        source_ref: str | None = None,
        metadata: dict[str, Any] | None = None,
        pre_chunks: list[TextChunk] | None = None,
        force: bool = False,
    ) -> SyncResult:
        """Synchronize one document to PG and Milvus with zero-search-gap versioning."""
        lock_token = uuid.uuid4().hex
        lock_acquired = await self._container.redis.set_if_absent(
            "lock", "sync", doc_id, value=lock_token, ttl_seconds=60
        )
        if not lock_acquired:
            return SyncResult(doc_id=doc_id, status="locked", error="Sync already in progress")

        content_hash = compute_content_hash(content)
        try:
            async with self._container.postgres.session() as session:
                existing = await session.get(KBDocument, doc_id)
                if (
                    existing is not None
                    and not force
                    and existing.sync_status == "synced"
                    and existing.content_hash == content_hash
                    and existing.shop_id == shop_id
                    and existing.doc_type == doc_type
                    and existing.title == title
                ):
                    return SyncResult(
                        doc_id=doc_id,
                        status="skipped",
                        chunk_count=existing.chunk_count,
                    )

                if existing is None:
                    doc = KBDocument(
                        doc_id=doc_id,
                        shop_id=shop_id,
                        doc_type=doc_type,
                        source_ref=source_ref,
                        title=title,
                        content=content,
                        content_hash=content_hash,
                        chunk_count=0,
                        sync_status="pending",
                        last_error=None,
                    )
                    session.add(doc)
                else:
                    existing.shop_id = shop_id
                    existing.doc_type = doc_type
                    existing.source_ref = source_ref
                    existing.title = title
                    existing.content = content
                    existing.content_hash = content_hash
                    existing.sync_status = "pending"
                    existing.last_error = None
                await session.commit()

            # Step 2: Type-aware chunking + embedding
            chunks = (
                pre_chunks
                if pre_chunks is not None
                else chunk_document(doc_type=doc_type, title=title, content=content)
            )
            if not chunks:
                raise ValueError(f"Document {doc_id} produced 0 chunks")

            vectors = await self._container.embedding.embed_texts([c.content for c in chunks])
            version = _next_version()

            base_meta = dict(metadata or {})
            if source_ref:
                base_meta.setdefault("source_ref", source_ref)

            rows: list[dict[str, Any]] = []
            safe_doc_id = truncate_utf8_bytes(doc_id, 64)
            safe_shop_id = truncate_utf8_bytes(shop_id, 32)
            safe_doc_type = truncate_utf8_bytes(doc_type, 24)
            safe_title = truncate_utf8_bytes(title, 252, suffix="...")
            for chunk, vec in zip(chunks, vectors, strict=True):
                chunk_meta = {**base_meta, "section": chunk.section}
                if chunk.page_no is not None:
                    chunk_meta["page_no"] = chunk.page_no
                meta_str = _encode_metadata_json(chunk_meta)
                rows.append(
                    {
                        "chunk_id": truncate_utf8_bytes(
                            f"{safe_doc_id}#v{version}#c{chunk.index:03d}", 96
                        ),
                        "shop_id": safe_shop_id,
                        "doc_id": safe_doc_id,
                        "version": version,
                        "doc_type": safe_doc_type,
                        "title": safe_title,
                        "content": truncate_utf8_bytes(chunk.content, 2040, suffix="..."),
                        "metadata_json": meta_str,
                        "embedding": vec,
                    }
                )

            # Step 3: Insert new version FIRST, then delete old versions (zero search gap)
            await self._container.milvus.insert_kb_chunks(rows)
            await self._container.milvus.delete_old_doc_versions(
                doc_id=doc_id,
                keep_version=version,
            )

            # Step 4: Mark PG synced
            async with self._container.postgres.session() as session:
                doc = await session.get(KBDocument, doc_id)
                if doc is not None:
                    doc.sync_status = "synced"
                    doc.chunk_count = len(rows)
                    doc.last_error = None
                    await session.commit()

            return SyncResult(
                doc_id=doc_id,
                status="synced",
                chunk_count=len(rows),
                version=version,
            )

        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"[:1000]
            logger.exception("Failed to sync KB document %s: %s", doc_id, err_msg)
            try:
                async with self._container.postgres.session() as session:
                    doc = await session.get(KBDocument, doc_id)
                    if doc is not None:
                        doc.sync_status = "failed"
                        doc.last_error = err_msg
                        await session.commit()
            except Exception:
                logger.exception("Failed to persist sync error for %s", doc_id)
            return SyncResult(doc_id=doc_id, status="failed", error=err_msg)
        finally:
            try:
                await self._container.redis.release_lock("lock", "sync", doc_id, token=lock_token)
            except Exception:
                pass

    async def delete_document(self, doc_id: str) -> SyncResult:
        """Delete chunks from Milvus and mark kb_documents row as deleted."""
        lock_token = uuid.uuid4().hex
        lock_acquired = await self._container.redis.set_if_absent(
            "lock", "sync", doc_id, value=lock_token, ttl_seconds=60
        )
        if not lock_acquired:
            return SyncResult(doc_id=doc_id, status="locked", error="Sync already in progress")

        try:
            await self._container.milvus.delete_doc_chunks(doc_id)
            async with self._container.postgres.session() as session:
                doc = await session.get(KBDocument, doc_id)
                if doc is None:
                    return SyncResult(doc_id=doc_id, status="deleted", chunk_count=0)
                doc.sync_status = "deleted"
                doc.chunk_count = 0
                doc.last_error = None
                await session.commit()
            return SyncResult(doc_id=doc_id, status="deleted", chunk_count=0)
        finally:
            try:
                await self._container.redis.release_lock("lock", "sync", doc_id, token=lock_token)
            except Exception:
                pass

    async def retry_failed_documents(self, limit: int = 50) -> dict[str, Any]:
        """Re-sync documents stuck in failed or pending state (for n8n compensation)."""
        async with self._container.postgres.session() as session:
            stmt = (
                select(KBDocument)
                .where(KBDocument.sync_status.in_(["failed", "pending"]))
                .limit(limit)
            )
            docs = list((await session.execute(stmt)).scalars().all())

        synced = 0
        failed = 0
        results: list[dict[str, Any]] = []
        for doc in docs:
            res = await self.sync_document(
                doc_id=doc.doc_id,
                shop_id=doc.shop_id,
                doc_type=doc.doc_type,
                title=doc.title,
                content=doc.content,
                source_ref=doc.source_ref,
                force=True,
            )
            if res.status == "synced":
                synced += 1
            else:
                failed += 1
            results.append(
                {
                    "doc_id": res.doc_id,
                    "status": res.status,
                    "chunk_count": res.chunk_count,
                    "error": res.error,
                }
            )

        return {
            "total": len(docs),
            "synced": synced,
            "failed": failed,
            "results": results,
        }

    async def search(
        self,
        *,
        query: str,
        shop_id: str | None = None,
        top_k: int = 5,
        doc_types: list[str] | None = None,
        include_global: bool = True,
        include_qa_memory: bool = True,
        qa_top_k: int = 2,
    ) -> dict[str, Any]:
        """Embed query once and search ecom_kb_chunks (and optionally ecom_qa_memory)."""
        start = time.perf_counter()
        query_vec = await self._container.embedding.embed_one(query)

        if include_qa_memory:
            kb_hits, qa_hits = await asyncio.gather(
                self._container.milvus.search_kb_chunks(
                    query_vector=query_vec,
                    shop_id=shop_id,
                    top_k=top_k,
                    doc_types=doc_types,
                    include_global=include_global,
                ),
                self._container.milvus.search_qa_memory(
                    query_vector=query_vec,
                    shop_id=shop_id,
                    top_k=qa_top_k,
                    include_global=include_global,
                ),
            )
        else:
            kb_hits = await self._container.milvus.search_kb_chunks(
                query_vector=query_vec,
                shop_id=shop_id,
                top_k=top_k,
                doc_types=doc_types,
                include_global=include_global,
            )
            qa_hits = []

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "query": query,
            "shop_id": shop_id,
            "latency_ms": latency_ms,
            "kb_top_score": kb_hits[0]["score"] if kb_hits else 0.0,
            "qa_top_score": qa_hits[0]["score"] if qa_hits else 0.0,
            "kb_hits": kb_hits,
            "qa_hits": qa_hits,
        }
