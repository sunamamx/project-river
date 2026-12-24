"""Operational automation endpoints for n8n scheduled workflows."""

from datetime import date

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.core.container import AppContainer
from app.core.security import require_write_api_key
from app.services.ops import (
    DailyDigestResponse,
    OpsAlertsResponse,
    OpsAutomationService,
    PromoteQAResponse,
)

router = APIRouter(prefix="/api/v1/ops", tags=["ops"])


class DailyDigestRequest(BaseModel):
    metric_date: date | None = None
    days: int = Field(default=1, ge=1, le=30)
    shop_id: str | None = Field(default=None, max_length=32)
    cluster_threshold: float = Field(default=0.80, ge=0.5, le=0.99)


class PromoteQARequest(BaseModel):
    shop_id: str | None = Field(default=None, max_length=32)
    limit: int = Field(default=50, ge=1, le=200)
    dedup_threshold: float = Field(default=0.92, ge=0.7, le=0.99)


@router.post(
    "/daily-digest",
    response_model=DailyDigestResponse,
    dependencies=[Depends(require_write_api_key)],
)
async def ops_daily_digest(
    request: Request,
    body: DailyDigestRequest | None = None,
) -> DailyDigestResponse:
    """Generate daily KPI snapshot + cosine-clustered pain points + Markdown digest."""
    req = body or DailyDigestRequest()
    container: AppContainer = request.app.state.container
    service = OpsAutomationService(container)
    return await service.generate_daily_digest(
        metric_date=req.metric_date,
        days=req.days,
        shop_id=req.shop_id,
        cluster_threshold=req.cluster_threshold,
    )


@router.post(
    "/promote-qa",
    response_model=PromoteQAResponse,
    dependencies=[Depends(require_write_api_key)],
)
async def ops_promote_qa(
    request: Request,
    body: PromoteQARequest | None = None,
) -> PromoteQAResponse:
    """Promote resolved human handoff replies into Milvus ecom_qa_memory."""
    req = body or PromoteQARequest()
    container: AppContainer = request.app.state.container
    service = OpsAutomationService(container)
    return await service.promote_resolved_qa(
        shop_id=req.shop_id,
        limit=req.limit,
        dedup_threshold=req.dedup_threshold,
    )


@router.get("/alerts", response_model=OpsAlertsResponse)
async def ops_alerts(
    request: Request,
    shop_id: str | None = Query(default=None),
    low_stock_threshold: int = Query(default=30, ge=1, le=500),
    high_return_threshold: float = Query(default=0.20, ge=0.01, le=1.0),
) -> OpsAlertsResponse:
    """Fetch stockout, slow-moving, high-return, and open-ticket alerts for n8n."""
    container: AppContainer = request.app.state.container
    service = OpsAutomationService(container)
    return await service.get_operational_alerts(
        shop_id=shop_id,
        low_stock_threshold=low_stock_threshold,
        high_return_threshold=high_return_threshold,
    )
