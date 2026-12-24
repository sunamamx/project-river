"""Unified data ingestion service for products, KB documents, and orders."""

import json
import logging
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.container import AppContainer
from app.db.models import Order, Product, Shop
from app.services.kb.chunker import compute_content_hash, render_product_kb_content
from app.services.kb.parser import build_file_doc_id, chunk_parsed_document, parse_file_bytes
from app.services.kb.sync import KBSyncService

logger = logging.getLogger(__name__)

KBDocType = Literal[
    "product",
    "policy",
    "logistics",
    "faq",
    "company_profile",
    "company_policy",
    "campaign_plan",
    "staff_directory",
]
ALLOWED_KB_DOC_TYPES = {
    "product",
    "policy",
    "logistics",
    "faq",
    "company_profile",
    "company_policy",
    "campaign_plan",
    "staff_directory",
}


class ProductIngestItem(BaseModel):
    product_id: str = Field(..., min_length=1, max_length=64)
    shop_id: str = Field(..., min_length=1, max_length=32)
    sku_code: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=200)
    category: str = Field(default="", max_length=64)
    price: Decimal = Field(..., ge=0)
    cost: Decimal = Field(..., ge=0)
    stock: int = Field(default=0, ge=0)
    sales_7d: int = Field(default=0, ge=0)
    return_rate_30d: Decimal = Field(default=Decimal("0.0000"), ge=0, le=1)
    specs_json: dict[str, Any] = Field(default_factory=dict)
    selling_points: str = Field(default="")
    status: Literal["on_sale", "off_shelf", "low_stock"] = "on_sale"


class KBDocumentIngestItem(BaseModel):
    doc_id: str = Field(..., min_length=1, max_length=64)
    shop_id: str = Field(..., min_length=1, max_length=32)
    doc_type: Literal[
        "product",
        "policy",
        "logistics",
        "faq",
        "company_profile",
        "company_policy",
        "campaign_plan",
        "staff_directory",
    ]
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1)
    source_ref: str | None = Field(default=None, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class OrderIngestItem(BaseModel):
    order_id: str = Field(..., min_length=1, max_length=64)
    shop_id: str = Field(..., min_length=1, max_length=32)
    buyer_id: str = Field(..., min_length=1, max_length=64)
    product_id: str = Field(..., min_length=1, max_length=64)
    sku_spec: str = Field(default="", max_length=64)
    quantity: int = Field(default=1, ge=1)
    pay_amount: Decimal = Field(..., ge=0)
    order_status: Literal["paid", "shipped", "delivered", "refunding", "closed"] = "paid"
    carrier: str = Field(default="", max_length=32)
    tracking_no: str = Field(default="", max_length=64)
    logistics_json: list[dict[str, Any]] = Field(default_factory=list)
    after_sales_status: Literal["none", "return_requested", "refunded", "dispute"] = "none"


class IngestService:
    """Orchestrates PG upserts and Milvus KB dual-write synchronization."""

    def __init__(self, container: AppContainer) -> None:
        self._container = container
        self._kb_sync = KBSyncService(container)

    async def ingest_products(
        self,
        items: list[ProductIngestItem],
        *,
        sync_kb: bool = True,
        force_sync: bool = False,
    ) -> dict[str, Any]:
        upserted = 0
        kb_synced = 0
        kb_skipped = 0
        failed = 0
        results: list[dict[str, Any]] = []

        for item in items:
            try:
                product_dict = item.model_dump()
                kb_content = render_product_kb_content(product_dict)
                content_hash = compute_content_hash(
                    kb_content + json.dumps(item.specs_json, sort_keys=True, ensure_ascii=False)
                )

                async with self._container.postgres.session() as session:
                    shop = await session.get(Shop, item.shop_id)
                    if shop is None:
                        raise ValueError(f"Unknown shop_id: {item.shop_id}")

                    existing = await session.get(Product, item.product_id)
                    if existing is None:
                        session.add(
                            Product(
                                product_id=item.product_id,
                                shop_id=item.shop_id,
                                sku_code=item.sku_code,
                                title=item.title,
                                category=item.category,
                                price=item.price,
                                cost=item.cost,
                                stock=item.stock,
                                sales_7d=item.sales_7d,
                                return_rate_30d=item.return_rate_30d,
                                specs_json=item.specs_json,
                                selling_points=item.selling_points,
                                status=item.status,
                                content_hash=content_hash,
                            )
                        )
                    else:
                        existing.shop_id = item.shop_id
                        existing.sku_code = item.sku_code
                        existing.title = item.title
                        existing.category = item.category
                        existing.price = item.price
                        existing.cost = item.cost
                        existing.stock = item.stock
                        existing.sales_7d = item.sales_7d
                        existing.return_rate_30d = item.return_rate_30d
                        existing.specs_json = item.specs_json
                        existing.selling_points = item.selling_points
                        existing.status = item.status
                        existing.content_hash = content_hash
                    await session.commit()
                upserted += 1

                kb_status = "disabled"
                kb_error = None
                if sync_kb:
                    sync_res = await self._kb_sync.sync_document(
                        doc_id=f"prod_{item.product_id}"[:64],
                        shop_id=item.shop_id,
                        doc_type="product",
                        title=item.title,
                        content=kb_content,
                        source_ref=item.product_id,
                        metadata={
                            "product_id": item.product_id,
                            "sku_code": item.sku_code,
                            "category": item.category,
                        },
                        force=force_sync,
                    )
                    kb_status = sync_res.status
                    kb_error = sync_res.error
                    if sync_res.status == "synced":
                        kb_synced += 1
                    elif sync_res.status == "skipped":
                        kb_skipped += 1
                    else:
                        failed += 1

                results.append(
                    {
                        "product_id": item.product_id,
                        "pg_status": "upserted",
                        "kb_status": kb_status,
                        "error": kb_error,
                    }
                )
            except Exception as exc:
                failed += 1
                logger.exception("Product ingest failed for %s", item.product_id)
                results.append(
                    {
                        "product_id": item.product_id,
                        "pg_status": "failed",
                        "kb_status": "skipped",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )

        return {
            "total": len(items),
            "upserted": upserted,
            "kb_synced": kb_synced,
            "kb_skipped": kb_skipped,
            "failed": failed,
            "results": results,
        }

    async def ingest_kb_documents(
        self,
        items: list[KBDocumentIngestItem],
        *,
        force_sync: bool = False,
    ) -> dict[str, Any]:
        synced = 0
        skipped = 0
        failed = 0
        results: list[dict[str, Any]] = []

        for item in items:
            if item.shop_id not in ("GLOBAL", "INTERNAL"):
                async with self._container.postgres.session() as session:
                    shop = await session.get(Shop, item.shop_id)
                if shop is None:
                    failed += 1
                    results.append(
                        {
                            "doc_id": item.doc_id,
                            "status": "failed",
                            "chunk_count": 0,
                            "version": None,
                            "error": f"ValueError: Unknown shop_id: {item.shop_id}",
                        }
                    )
                    continue

            res = await self._kb_sync.sync_document(
                doc_id=item.doc_id,
                shop_id=item.shop_id,
                doc_type=item.doc_type,
                title=item.title,
                content=item.content,
                source_ref=item.source_ref,
                metadata=item.metadata,
                force=force_sync,
            )
            if res.status == "synced":
                synced += 1
            elif res.status == "skipped":
                skipped += 1
            else:
                failed += 1
            results.append(
                {
                    "doc_id": res.doc_id,
                    "status": res.status,
                    "chunk_count": res.chunk_count,
                    "version": res.version,
                    "error": res.error,
                }
            )

        return {
            "total": len(items),
            "synced": synced,
            "skipped": skipped,
            "failed": failed,
            "results": results,
        }

    async def ingest_kb_file(
        self,
        *,
        file_name: str,
        raw_bytes: bytes,
        shop_id: str = "INTERNAL",
        doc_type: str = "company_policy",
        doc_id: str | None = None,
        title: str | None = None,
        force_sync: bool = False,
    ) -> dict[str, Any]:
        """Parse an uploaded PDF/DOCX/MD/TXT file and sync it to PG + Milvus."""
        if doc_type not in ALLOWED_KB_DOC_TYPES:
            raise ValueError(f"Unsupported doc_type: {doc_type}")

        if shop_id not in ("GLOBAL", "INTERNAL"):
            async with self._container.postgres.session() as session:
                shop = await session.get(Shop, shop_id)
            if shop is None:
                raise ValueError(f"Unknown shop_id: {shop_id}")

        parsed = parse_file_bytes(file_name, raw_bytes)
        final_title = (title or parsed.title).strip()[:200] or parsed.file_name[:200]
        final_doc_id = (doc_id or build_file_doc_id(parsed.file_name, shop_id)).strip()[:64]
        chunks = chunk_parsed_document(parsed, doc_type=doc_type, title=final_title)

        res = await self._kb_sync.sync_document(
            doc_id=final_doc_id,
            shop_id=shop_id,
            doc_type=doc_type,
            title=final_title,
            content=parsed.full_text,
            source_ref=parsed.file_name[:64],
            metadata=parsed.metadata,
            pre_chunks=chunks,
            force=force_sync,
        )
        return {
            "doc_id": res.doc_id,
            "file_name": parsed.file_name,
            "file_ext": parsed.file_ext,
            "title": final_title,
            "shop_id": shop_id,
            "doc_type": doc_type,
            "page_count": parsed.page_count,
            "char_count": len(parsed.full_text),
            "status": res.status,
            "chunk_count": res.chunk_count,
            "version": res.version,
            "error": res.error,
        }

    async def ingest_orders(self, items: list[OrderIngestItem]) -> dict[str, Any]:
        upserted = 0
        failed = 0
        results: list[dict[str, Any]] = []

        for item in items:
            try:
                async with self._container.postgres.session() as session:
                    shop = await session.get(Shop, item.shop_id)
                    if shop is None:
                        raise ValueError(f"Unknown shop_id: {item.shop_id}")
                    product = await session.get(Product, item.product_id)
                    if product is None:
                        raise ValueError(f"Unknown product_id: {item.product_id}")

                    existing = await session.get(Order, item.order_id)
                    if existing is None:
                        session.add(
                            Order(
                                order_id=item.order_id,
                                shop_id=item.shop_id,
                                buyer_id=item.buyer_id,
                                product_id=item.product_id,
                                sku_spec=item.sku_spec,
                                quantity=item.quantity,
                                pay_amount=item.pay_amount,
                                order_status=item.order_status,
                                carrier=item.carrier,
                                tracking_no=item.tracking_no,
                                logistics_json=item.logistics_json,
                                after_sales_status=item.after_sales_status,
                            )
                        )
                    else:
                        existing.shop_id = item.shop_id
                        existing.buyer_id = item.buyer_id
                        existing.product_id = item.product_id
                        existing.sku_spec = item.sku_spec
                        existing.quantity = item.quantity
                        existing.pay_amount = item.pay_amount
                        existing.order_status = item.order_status
                        existing.carrier = item.carrier
                        existing.tracking_no = item.tracking_no
                        existing.logistics_json = item.logistics_json
                        existing.after_sales_status = item.after_sales_status
                    await session.commit()
                upserted += 1
                results.append({"order_id": item.order_id, "status": "upserted", "error": None})
            except Exception as exc:
                failed += 1
                logger.exception("Order ingest failed for %s", item.order_id)
                results.append(
                    {
                        "order_id": item.order_id,
                        "status": "failed",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )

        return {
            "total": len(items),
            "upserted": upserted,
            "failed": failed,
            "results": results,
        }
