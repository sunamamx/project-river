"""Knowledge base search (also exposed to Dify HTTP Tool) and document deletion routes."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select

from app.core.container import AppContainer
from app.core.security import require_write_api_key
from app.db.models import KBDocument
from app.services.kb.sync import KBSyncService

router = APIRouter(prefix="/api/v1/kb", tags=["kb"])


class KBSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    shop_id: str | None = Field(default=None, max_length=32)
    top_k: int = Field(default=5, ge=1, le=20)
    doc_types: (
        list[
            Literal[
                "product",
                "policy",
                "logistics",
                "faq",
                "company_profile",
                "company_policy",
                "campaign_plan",
                "staff_directory",
            ]
        ]
        | None
    ) = None
    include_global: bool = True
    include_qa_memory: bool = True
    qa_top_k: int = Field(default=2, ge=1, le=10)


@router.post("/search")
async def search_kb(payload: KBSearchRequest, request: Request) -> dict[str, Any]:
    container: AppContainer = request.app.state.container
    kb_sync = KBSyncService(container)
    return await kb_sync.search(
        query=payload.query,
        shop_id=payload.shop_id,
        top_k=payload.top_k,
        doc_types=payload.doc_types,
        include_global=payload.include_global,
        include_qa_memory=payload.include_qa_memory,
        qa_top_k=payload.qa_top_k,
    )


@router.get("/documents")
async def list_kb_documents(
    request: Request,
    shop_id: str | None = Query(default=None, max_length=32),
    doc_type: str | None = Query(default=None, max_length=24),
    sync_status: str | None = Query(default=None, max_length=16),
    include_deleted: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """List ingested KB documents from PostgreSQL with optional scope/type filters."""
    container: AppContainer = request.app.state.container
    conditions = []
    if shop_id:
        conditions.append(KBDocument.shop_id == shop_id)
    if doc_type:
        conditions.append(KBDocument.doc_type == doc_type)
    if sync_status:
        conditions.append(KBDocument.sync_status == sync_status)
    elif not include_deleted:
        conditions.append(KBDocument.sync_status != "deleted")

    async with container.postgres.session() as session:
        summary_stmt = select(
            func.count(KBDocument.doc_id),
            func.coalesce(func.sum(KBDocument.chunk_count), 0),
        )
        list_stmt = select(KBDocument)
        for cond in conditions:
            summary_stmt = summary_stmt.where(cond)
            list_stmt = list_stmt.where(cond)

        total, total_chunks = (await session.execute(summary_stmt)).one()
        rows = list(
            (
                await session.execute(
                    list_stmt.order_by(desc(KBDocument.updated_at)).offset(offset).limit(limit)
                )
            )
            .scalars()
            .all()
        )

    items = [
        {
            "doc_id": d.doc_id,
            "shop_id": d.shop_id,
            "doc_type": d.doc_type,
            "title": d.title,
            "source_ref": d.source_ref,
            "chunk_count": d.chunk_count,
            "sync_status": d.sync_status,
            "last_error": d.last_error,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        }
        for d in rows
    ]
    return {
        "total": int(total or 0),
        "total_chunks": int(total_chunks or 0),
        "limit": limit,
        "offset": offset,
        "items": items,
    }


@router.delete("/{doc_id}", dependencies=[Depends(require_write_api_key)])
async def delete_kb_document(doc_id: str, request: Request) -> dict[str, Any]:
    container: AppContainer = request.app.state.container
    kb_sync = KBSyncService(container)
    res = await kb_sync.delete_document(doc_id)
    if res.status == "locked":
        raise HTTPException(status_code=409, detail=res.error or "Sync lock active")
    return {
        "doc_id": res.doc_id,
        "status": res.status,
        "chunk_count": res.chunk_count,
    }
