"""Handoff ticket management and human resolution endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.container import AppContainer
from app.core.security import require_write_api_key
from app.services.cs import TicketAlreadyResolvedError, TicketNotFoundError, TicketService
from app.services.cs.schemas import (
    ResolveTicketRequest,
    ResolveTicketResponse,
    TicketListResponse,
)

router = APIRouter(prefix="/api/v1/tickets", tags=["tickets"])


@router.get("", response_model=TicketListResponse)
async def list_tickets(
    request: Request,
    shop_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> TicketListResponse:
    """List human handoff tickets filterable by shop_id and status."""
    container: AppContainer = request.app.state.container
    service = TicketService(container)
    return await service.list_tickets(shop_id=shop_id, status=status, limit=limit)


@router.post(
    "/{ticket_id}/resolve",
    response_model=ResolveTicketResponse,
    dependencies=[Depends(require_write_api_key)],
)
async def resolve_ticket(
    ticket_id: str,
    body: ResolveTicketRequest,
    request: Request,
) -> ResolveTicketResponse:
    """Record human agent reply and mark ticket resolved/ignored (for QA flywheel)."""
    container: AppContainer = request.app.state.container
    service = TicketService(container)
    try:
        return await service.resolve_ticket(
            ticket_id=ticket_id,
            human_reply=body.human_reply,
            status=body.status,
        )
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TicketAlreadyResolvedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
