"""Smart Customer Service direct chat and conversation history endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.adapters.base import InboundMessage
from app.core.container import AppContainer
from app.core.security import enforce_public_llm_rate_limit
from app.services.cs import (
    RateLimitExceededError,
    ShopNotFoundError,
    SmartCSEngine,
    TicketService,
)
from app.services.cs.schemas import (
    ConversationListResponse,
    CSChatRequest,
    CSChatResponse,
)

router = APIRouter(prefix="/api/v1/cs", tags=["cs"])


@router.post(
    "/chat",
    response_model=CSChatResponse,
    dependencies=[Depends(enforce_public_llm_rate_limit)],
)
async def cs_chat(body: CSChatRequest, request: Request) -> CSChatResponse:
    """Direct buyer chat endpoint for demo workbench and automated evaluation."""
    container: AppContainer = request.app.state.container
    inbound = InboundMessage(
        platform=body.platform,
        shop_id=body.shop_id,
        buyer_id=body.buyer_id,
        external_msg_id=body.external_msg_id,
        content=body.content,
        order_id=body.order_id,
        product_id=body.product_id,
    )
    engine = SmartCSEngine(container)
    try:
        return await engine.handle_message(inbound)
    except ShopNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RateLimitExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    request: Request,
    shop_id: str | None = Query(default=None),
    buyer_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    include_messages: bool = Query(default=True),
) -> ConversationListResponse:
    """Query recent customer service conversations and their messages."""
    container: AppContainer = request.app.state.container
    service = TicketService(container)
    return await service.list_conversations(
        shop_id=shop_id,
        buyer_id=buyer_id,
        status=status,
        limit=limit,
        include_messages=include_messages,
    )
