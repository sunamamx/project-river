"""Platform webhook endpoints for Kuaishou and Douyin buyer messages."""

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.adapters import OutboundReply, get_adapter
from app.core.container import AppContainer
from app.core.security import enforce_public_llm_rate_limit
from app.services.cs import RateLimitExceededError, ShopNotFoundError, SmartCSEngine

router = APIRouter(
    prefix="/api/v1/webhooks",
    tags=["webhooks"],
    dependencies=[Depends(enforce_public_llm_rate_limit)],
)


async def _process_webhook(platform: str, request: Request) -> dict[str, Any]:
    container: AppContainer = request.app.state.container
    adapter = get_adapter(platform, container.settings)

    raw_body = await request.body()
    if not adapter.verify_signature(raw_body, request.headers):
        raise HTTPException(status_code=401, detail=f"Invalid {platform} webhook signature")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Webhook body must be a JSON object")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {exc}") from exc

    try:
        inbound = adapter.parse_webhook(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    engine = SmartCSEngine(container)
    try:
        cs_resp = await engine.handle_message(inbound)
    except ShopNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RateLimitExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    outbound = OutboundReply(
        platform=cs_resp.platform,
        shop_id=cs_resp.shop_id,
        buyer_id=cs_resp.buyer_id,
        conv_id=cs_resp.conv_id,
        reply_text=cs_resp.reply_text,
        decision=cs_resp.decision,
        handoff_ticket_id=cs_resp.handoff_ticket_id,
        duplicate=cs_resp.duplicate,
        trace_id=cs_resp.trace_id,
        metadata={
            "intent": cs_resp.intent,
            "risk_level": cs_resp.risk_level,
            "confidence": cs_resp.confidence,
            "top_retrieval_score": cs_resp.top_retrieval_score,
            "cited_chunk_ids": cs_resp.cited_chunk_ids,
            "handoff_reason": cs_resp.handoff_reason,
            "latency_ms": cs_resp.latency_ms,
        },
    )
    return adapter.format_outbound(outbound)


@router.post("/kuaishou")
async def kuaishou_webhook(request: Request) -> dict[str, Any]:
    """Receive Kuaishou buyer IM webhook and return normalized reply."""
    return await _process_webhook("kuaishou", request)


@router.post("/douyin")
async def douyin_webhook(request: Request) -> dict[str, Any]:
    """Receive Douyin buyer IM webhook and return normalized reply."""
    return await _process_webhook("douyin", request)
