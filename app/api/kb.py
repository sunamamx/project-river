"""Knowledge base search (also exposed to Dify HTTP Tool) and document deletion routes."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.container import AppContainer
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


@router.delete("/{doc_id}")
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
