"""Unit tests for PG <-> Milvus dual-write sync, locking, rollback, and QA dedup."""

import json
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.config import Settings
from app.db.milvus_client import MilvusStore
from app.db.models import KBDocument
from app.services.kb.chunker import compute_content_hash
from app.services.kb.sync import KBSyncService
from tests.conftest import make_mock_container


class FakeSession:
    """In-memory fake AsyncSession supporting get/add/commit/execute for KBDocument."""

    def __init__(self, store: dict[str, KBDocument]) -> None:
        self._store = store
        self.committed = 0

    async def get(self, model: Any, pk: str) -> Any:
        if model is KBDocument:
            return self._store.get(pk)
        return None

    def add(self, obj: Any) -> None:
        if isinstance(obj, KBDocument):
            self._store[obj.doc_id] = obj

    async def commit(self) -> None:
        self.committed += 1

    async def execute(self, stmt: Any) -> Any:
        res = MagicMock()
        failed_docs = [
            d for d in self._store.values() if d.sync_status in ("failed", "pending")
        ]
        res.scalars.return_value.all.return_value = failed_docs
        return res


def _attach_fake_pg(container: Any, store: dict[str, KBDocument]) -> None:
    @asynccontextmanager
    async def _session():
        yield FakeSession(store)

    container.postgres.session = _session


async def test_sync_document_zero_gap_order_and_idempotency() -> None:
    container = make_mock_container()
    pg_store: dict[str, KBDocument] = {}
    _attach_fake_pg(container, pg_store)

    call_order: list[str] = []
    container.redis.set_if_absent = AsyncMock(return_value=True)
    container.redis.release_lock = AsyncMock(return_value=True)
    container.embedding.embed_texts = AsyncMock(return_value=[[0.1] * 1024, [0.2] * 1024])

    async def _insert(rows: list[dict[str, Any]]) -> int:
        call_order.append("insert")
        return len(rows)

    async def _delete_old(doc_id: str, keep_version: int) -> None:
        call_order.append("delete_old")

    container.milvus.insert_kb_chunks = AsyncMock(side_effect=_insert)
    container.milvus.delete_old_doc_versions = AsyncMock(side_effect=_delete_old)

    service = KBSyncService(container)
    faq_content = "Q: 发货时间？\nA: 48小时内。\n\nQ: 运费险？\nA: 全店赠送。"
    res = await service.sync_document(
        doc_id="doc_faq_1",
        shop_id="GLOBAL",
        doc_type="faq",
        title="通用FAQ",
        content=faq_content,
    )

    assert res.status == "synced"
    assert res.chunk_count == 2
    assert call_order == ["insert", "delete_old"]
    assert pg_store["doc_faq_1"].sync_status == "synced"
    assert pg_store["doc_faq_1"].chunk_count == 2
    container.redis.release_lock.assert_awaited_once()

    # Second call with identical content skips re-embedding
    container.embedding.embed_texts.reset_mock()
    res2 = await service.sync_document(
        doc_id="doc_faq_1",
        shop_id="GLOBAL",
        doc_type="faq",
        title="通用FAQ",
        content=faq_content,
    )
    assert res2.status == "skipped"
    container.embedding.embed_texts.assert_not_awaited()


async def test_sync_document_lock_contention() -> None:
    container = make_mock_container()
    container.redis.set_if_absent = AsyncMock(return_value=False)

    service = KBSyncService(container)
    res = await service.sync_document(
        doc_id="doc_locked",
        shop_id="GLOBAL",
        doc_type="policy",
        title="规则",
        content="内容",
    )
    assert res.status == "locked"


async def test_sync_document_failure_records_error_and_releases_lock() -> None:
    container = make_mock_container()
    pg_store: dict[str, KBDocument] = {}
    _attach_fake_pg(container, pg_store)

    container.redis.set_if_absent = AsyncMock(return_value=True)
    container.redis.release_lock = AsyncMock(return_value=True)
    container.embedding.embed_texts = AsyncMock(side_effect=RuntimeError("bge-m3 timeout"))

    service = KBSyncService(container)
    res = await service.sync_document(
        doc_id="doc_fail_1",
        shop_id="ks_apparel_01",
        doc_type="policy",
        title="退换货",
        content="7天无理由",
    )

    assert res.status == "failed"
    assert "bge-m3 timeout" in (res.error or "")
    assert pg_store["doc_fail_1"].sync_status == "failed"
    assert "bge-m3 timeout" in (pg_store["doc_fail_1"].last_error or "")
    container.redis.release_lock.assert_awaited_once()

    # Retry failed succeeds once embedding recovers
    container.embedding.embed_texts = AsyncMock(return_value=[[0.5] * 1024])
    container.milvus.insert_kb_chunks = AsyncMock(return_value=1)
    container.milvus.delete_old_doc_versions = AsyncMock(return_value=None)

    retry_summary = await service.retry_failed_documents(limit=10)
    assert retry_summary["total"] == 1
    assert retry_summary["synced"] == 1
    assert pg_store["doc_fail_1"].sync_status == "synced"


async def test_delete_document_cleans_milvus_and_marks_deleted() -> None:
    container = make_mock_container()
    pg_store: dict[str, KBDocument] = {
        "doc_del_1": KBDocument(
            doc_id="doc_del_1",
            shop_id="GLOBAL",
            doc_type="policy",
            title="旧规则",
            content="旧内容",
            content_hash=compute_content_hash("旧内容"),
            chunk_count=2,
            sync_status="synced",
        )
    }
    _attach_fake_pg(container, pg_store)
    container.redis.set_if_absent = AsyncMock(return_value=True)
    container.redis.release_lock = AsyncMock(return_value=True)
    container.milvus.delete_doc_chunks = AsyncMock(return_value=None)

    service = KBSyncService(container)
    res = await service.delete_document("doc_del_1")
    assert res.status == "deleted"
    assert pg_store["doc_del_1"].sync_status == "deleted"
    assert pg_store["doc_del_1"].chunk_count == 0
    container.milvus.delete_doc_chunks.assert_awaited_once_with("doc_del_1")
    container.redis.release_lock.assert_awaited_once()


async def test_sync_document_enforces_milvus_utf8_byte_limits_and_valid_json() -> None:
    container = make_mock_container()
    pg_store: dict[str, KBDocument] = {}
    _attach_fake_pg(container, pg_store)

    inserted_rows: list[dict[str, Any]] = []
    container.redis.set_if_absent = AsyncMock(return_value=True)
    container.redis.release_lock = AsyncMock(return_value=True)
    container.embedding.embed_texts = AsyncMock(return_value=[[0.1] * 1024])

    async def _capture_insert(rows: list[dict[str, Any]]) -> int:
        inserted_rows.extend(rows)
        return len(rows)

    container.milvus.insert_kb_chunks = AsyncMock(side_effect=_capture_insert)
    container.milvus.delete_old_doc_versions = AsyncMock(return_value=None)

    service = KBSyncService(container)
    long_title = "超长中文商品标题测试" * 15  # 150 chars = 450 UTF-8 bytes (> 256)
    long_content = "## 完整尺码推荐表\n" + ("身高体重尺码建议详情" * 100)  # 3000+ bytes
    res = await service.sync_document(
        doc_id="doc_utf8_test",
        shop_id="ks_apparel_01",
        doc_type="product",
        title=long_title,
        content=long_content,
        metadata={"extra": "中文扩展元数据" * 100},
    )
    assert res.status == "synced"
    assert len(inserted_rows) == 1
    row = inserted_rows[0]
    assert len(row["title"].encode("utf-8")) <= 256
    assert len(row["content"].encode("utf-8")) <= 2048
    assert len(row["metadata_json"].encode("utf-8")) <= 1024
    # Must remain valid JSON even after truncation fallback
    parsed_meta = json.loads(row["metadata_json"])
    assert isinstance(parsed_meta, dict)


@pytest.mark.asyncio
async def test_milvus_upsert_qa_memory_dedup() -> None:
    settings = Settings()
    store = MilvusStore(settings)
    fake_client = MagicMock()
    store._client = fake_client

    # High similarity (>= 0.92) -> should reuse existing qa_id
    store.search_qa_memory = AsyncMock(
        return_value=[{"id": "qa_existing_01", "qa_id": "qa_existing_01", "score": 0.95}]
    )
    row = {
        "qa_id": "qa_new_99",
        "shop_id": "ks_apparel_01",
        "intent": "size_fit",
        "question": "175 140斤穿什么码",
        "answer": "建议选L码",
        "source_ticket_id": "tk_01",
        "embedding": [0.1] * 1024,
    }
    res = await store.upsert_qa_memory(row, dedup_threshold=0.92)
    assert res == {"action": "dedup_updated", "qa_id": "qa_existing_01"}
    fake_client.upsert.assert_called_once()
    upserted_row = fake_client.upsert.call_args.kwargs["data"][0]
    assert upserted_row["qa_id"] == "qa_existing_01"

    # Low similarity (< 0.92) -> should keep new qa_id
    fake_client.reset_mock()
    store.search_qa_memory = AsyncMock(
        return_value=[{"id": "qa_existing_01", "qa_id": "qa_existing_01", "score": 0.72}]
    )
    res2 = await store.upsert_qa_memory(row, dedup_threshold=0.92)
    assert res2 == {"action": "inserted", "qa_id": "qa_new_99"}
