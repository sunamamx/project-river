"""Unified data ingestion API routes (called by n8n workflows and seed scripts)."""

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core.container import AppContainer
from app.services.ingest import (
    IngestService,
    KBDocumentIngestItem,
    OrderIngestItem,
    ProductIngestItem,
)
from app.services.kb.sync import KBSyncService

router = APIRouter(prefix="/api/v1/ingest", tags=["ingest"])


class ProductIngestRequest(BaseModel):
    items: list[ProductIngestItem] = Field(..., min_length=1, max_length=200)
    sync_kb: bool = True
    force_sync: bool = False


class KBDocumentIngestRequest(BaseModel):
    items: list[KBDocumentIngestItem] = Field(..., min_length=1, max_length=200)
    force_sync: bool = False


class OrderIngestRequest(BaseModel):
    items: list[OrderIngestItem] = Field(..., min_length=1, max_length=500)


class SyncFailedRequest(BaseModel):
    limit: int = Field(default=50, ge=1, le=200)


@router.post("/products")
async def ingest_products(payload: ProductIngestRequest, request: Request) -> dict[str, Any]:
    container: AppContainer = request.app.state.container
    service = IngestService(container)
    return await service.ingest_products(
        payload.items,
        sync_kb=payload.sync_kb,
        force_sync=payload.force_sync,
    )


@router.post("/kb")
async def ingest_kb(payload: KBDocumentIngestRequest, request: Request) -> dict[str, Any]:
    container: AppContainer = request.app.state.container
    service = IngestService(container)
    return await service.ingest_kb_documents(payload.items, force_sync=payload.force_sync)


@router.post("/orders")
async def ingest_orders(payload: OrderIngestRequest, request: Request) -> dict[str, Any]:
    container: AppContainer = request.app.state.container
    service = IngestService(container)
    return await service.ingest_orders(payload.items)


@router.post("/sync-failed")
async def sync_failed_documents(
    request: Request,
    payload: SyncFailedRequest | None = None,
) -> dict[str, Any]:
    container: AppContainer = request.app.state.container
    kb_sync = KBSyncService(container)
    limit = payload.limit if payload is not None else 50
    return await kb_sync.retry_failed_documents(limit=limit)
