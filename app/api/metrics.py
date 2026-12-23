"""Real-time KPI & 6-shop overview metrics endpoint."""

from fastapi import APIRouter, Query, Request

from app.core.container import AppContainer
from app.services.metrics import MetricsOverviewResponse, MetricsService

router = APIRouter(prefix="/api/v1/metrics", tags=["metrics"])


@router.get("/overview", response_model=MetricsOverviewResponse)
async def metrics_overview(
    request: Request,
    days: int = Query(default=7, ge=1, le=90),
    shop_id: str | None = Query(default=None),
) -> MetricsOverviewResponse:
    """Aggregate live CS quality KPIs and 6-shop operational overview."""
    container: AppContainer = request.app.state.container
    service = MetricsService(container)
    return await service.get_overview(days=days, shop_id=shop_id)
