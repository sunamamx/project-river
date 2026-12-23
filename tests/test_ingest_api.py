"""Unit tests for ingest & KB REST APIs and seed dataset validation."""

from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient

from app.db.models import KBDocument, Order, Product, Shop
from app.main import create_app
from app.services.ingest import KBDocumentIngestItem, OrderIngestItem, ProductIngestItem
from scripts.seed_data import KB_DOCS_SEED, ORDERS_SEED, PRODUCTS_SEED, SHOPS_SEED
from tests.conftest import make_mock_container


class FakeIngestSession:
    """In-memory fake AsyncSession for Shop / Product / Order / KBDocument API tests."""

    def __init__(
        self,
        shops: dict[str, Shop],
        products: dict[str, Product],
        orders: dict[str, Order],
        kb_docs: dict[str, KBDocument],
    ) -> None:
        self._shops = shops
        self._products = products
        self._orders = orders
        self._kb_docs = kb_docs

    async def get(self, model: Any, pk: str) -> Any:
        if model is Shop:
            return self._shops.get(pk)
        if model is Product:
            return self._products.get(pk)
        if model is Order:
            return self._orders.get(pk)
        if model is KBDocument:
            return self._kb_docs.get(pk)
        return None

    def add(self, obj: Any) -> None:
        if isinstance(obj, Shop):
            self._shops[obj.shop_id] = obj
        elif isinstance(obj, Product):
            self._products[obj.product_id] = obj
        elif isinstance(obj, Order):
            self._orders[obj.order_id] = obj
        elif isinstance(obj, KBDocument):
            self._kb_docs[obj.doc_id] = obj

    async def commit(self) -> None:
        return None

    async def execute(self, stmt: Any) -> Any:
        res = MagicMock()
        failed_docs = [
            d for d in self._kb_docs.values() if d.sync_status in ("failed", "pending")
        ]
        res.scalars.return_value.all.return_value = failed_docs
        return res


def _setup_ingest_container() -> tuple[Any, dict[str, Any]]:
    container = make_mock_container()
    stores: dict[str, Any] = {
        "shops": {
            "ks_apparel_01": Shop(
                shop_id="ks_apparel_01",
                name="测试男装店",
                platform="kuaishou",
                category="apparel",
            )
        },
        "products": {},
        "orders": {},
        "kb_docs": {},
    }

    @asynccontextmanager
    async def _session():
        yield FakeIngestSession(
            stores["shops"], stores["products"], stores["orders"], stores["kb_docs"]
        )

    container.postgres.session = _session
    container.redis.set_if_absent = AsyncMock(return_value=True)
    container.redis.release_lock = AsyncMock(return_value=True)
    container.embedding.embed_texts = AsyncMock(
        side_effect=lambda texts: [[0.1] * 1024 for _ in texts]
    )
    container.milvus.insert_kb_chunks = AsyncMock(side_effect=lambda rows: len(rows))
    container.milvus.delete_old_doc_versions = AsyncMock(return_value=None)
    container.milvus.delete_doc_chunks = AsyncMock(return_value=None)
    return container, stores


def test_seed_dataset_schema_integrity() -> None:
    assert len(SHOPS_SEED) == 6
    shop_ids = {s["shop_id"] for s in SHOPS_SEED}

    products = [ProductIngestItem(**p) for p in PRODUCTS_SEED]
    assert len(products) >= 14
    product_ids = {p.product_id for p in products}
    for p in products:
        assert p.shop_id in shop_ids

    orders = [OrderIngestItem(**o) for o in ORDERS_SEED]
    assert len(orders) >= 8
    for o in orders:
        assert o.shop_id in shop_ids
        assert o.product_id in product_ids

    kb_docs = [KBDocumentIngestItem(**d) for d in KB_DOCS_SEED]
    assert len(kb_docs) >= 6
    for d in kb_docs:
        assert d.shop_id == "GLOBAL" or d.shop_id in shop_ids


def test_ingest_products_endpoint_success_and_unknown_shop() -> None:
    container, stores = _setup_ingest_container()
    app = create_app(settings=container.settings, container=container)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/ingest/products",
            json={
                "items": [
                    {
                        "product_id": "P-1",
                        "shop_id": "ks_apparel_01",
                        "sku_code": "SKU-1",
                        "title": "纯棉卫衣",
                        "price": "129.00",
                        "cost": "55.00",
                        "stock": 50,
                    },
                    {
                        "product_id": "P-BAD",
                        "shop_id": "nonexistent_shop",
                        "sku_code": "SKU-BAD",
                        "title": "无效店铺商品",
                        "price": "99.00",
                        "cost": "40.00",
                    },
                ],
                "sync_kb": True,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["upserted"] == 1
        assert body["kb_synced"] == 1
        assert body["failed"] == 1
        assert "P-1" in stores["products"]
        assert "prod_P-1" in stores["kb_docs"]


def test_ingest_kb_endpoint_validates_shop_id_and_allows_global() -> None:
    container, stores = _setup_ingest_container()
    app = create_app(settings=container.settings, container=container)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/ingest/kb",
            json={
                "items": [
                    {
                        "doc_id": "doc_global_1",
                        "shop_id": "GLOBAL",
                        "doc_type": "policy",
                        "title": "通用售后",
                        "content": "支持7天无理由退货。",
                    },
                    {
                        "doc_id": "doc_bad_shop",
                        "shop_id": "typo_shop_99",
                        "doc_type": "faq",
                        "title": "拼错店名",
                        "content": "Q: 测试\nA: 测试",
                    },
                ]
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["synced"] == 1
        assert body["failed"] == 1
        assert "doc_global_1" in stores["kb_docs"]
        assert "doc_bad_shop" not in stores["kb_docs"]
        assert "Unknown shop_id" in body["results"][1]["error"]


def test_ingest_orders_and_sync_failed_endpoints() -> None:
    container, stores = _setup_ingest_container()
    stores["products"]["P-1"] = Product(
        product_id="P-1",
        shop_id="ks_apparel_01",
        sku_code="SKU-1",
        title="纯棉卫衣",
        price=129,
        cost=55,
    )
    stores["kb_docs"]["doc_retry_1"] = KBDocument(
        doc_id="doc_retry_1",
        shop_id="GLOBAL",
        doc_type="policy",
        title="待重试规则",
        content="48小时内发货。",
        content_hash="old_hash",
        chunk_count=0,
        sync_status="failed",
    )

    app = create_app(settings=container.settings, container=container)
    with TestClient(app) as client:
        order_resp = client.post(
            "/api/v1/ingest/orders",
            json={
                "items": [
                    {
                        "order_id": "ORD-1",
                        "shop_id": "ks_apparel_01",
                        "buyer_id": "buyer_1",
                        "product_id": "P-1",
                        "pay_amount": "129.00",
                    },
                    {
                        "order_id": "ORD-BAD",
                        "shop_id": "ks_apparel_01",
                        "buyer_id": "buyer_1",
                        "product_id": "P-MISSING",
                        "pay_amount": "129.00",
                    },
                ]
            },
        )
        assert order_resp.status_code == 200
        order_body = order_resp.json()
        assert order_body["upserted"] == 1
        assert order_body["failed"] == 1
        assert "ORD-1" in stores["orders"]

        retry_resp = client.post("/api/v1/ingest/sync-failed", json={"limit": 10})
        assert retry_resp.status_code == 200
        retry_body = retry_resp.json()
        assert retry_body["total"] == 1
        assert retry_body["synced"] == 1


def test_kb_search_endpoint_returns_kb_and_qa_hits() -> None:
    container = make_mock_container()
    container.embedding.embed_one = AsyncMock(return_value=[0.1] * 1024)
    container.milvus.search_kb_chunks = AsyncMock(
        return_value=[
            {
                "id": "prod_KS-M-001#v1#c001",
                "chunk_id": "prod_KS-M-001#v1#c001",
                "score": 0.86,
                "source": "kb",
                "shop_id": "ks_apparel_01",
                "doc_id": "prod_KS-M-001",
                "doc_type": "product",
                "title": "重磅380g纯棉连帽卫衣",
                "content": "L码建议170-178cm 125-145斤",
            }
        ]
    )
    container.milvus.search_qa_memory = AsyncMock(return_value=[])

    app = create_app(settings=container.settings, container=container)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/kb/search",
            json={"query": "175 140斤穿什么码", "shop_id": "ks_apparel_01", "top_k": 3},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["kb_top_score"] == 0.86
        assert body["qa_top_score"] == 0.0
        assert len(body["kb_hits"]) == 1
        assert body["kb_hits"][0]["doc_id"] == "prod_KS-M-001"


def test_kb_delete_endpoint_success_and_409_when_locked() -> None:
    container, _ = _setup_ingest_container()
    app = create_app(settings=container.settings, container=container)
    with TestClient(app) as client:
        ok_resp = client.delete("/api/v1/kb/doc_ok")
        assert ok_resp.status_code == 200
        assert ok_resp.json()["status"] == "deleted"

    container.redis.set_if_absent = AsyncMock(return_value=False)
    with TestClient(app) as client:
        locked_resp = client.delete("/api/v1/kb/doc_busy")
        assert locked_resp.status_code == 409
