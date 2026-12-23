"""Kuaishou (快手小店) webhook adapter with sandbox bypass and HMAC verification."""

from collections.abc import Mapping
from typing import Any

from app.adapters.base import (
    InboundMessage,
    OutboundReply,
    PlatformAdapter,
    verify_hmac_sha256,
)
from app.core.config import Settings


class KuaishouAdapter(PlatformAdapter):
    """Adapter for Kuaishou Open Platform IM webhook payloads."""

    platform = "kuaishou"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def verify_signature(self, raw_body: bytes, headers: Mapping[str, str]) -> bool:
        if self._settings.platform_sandbox_mode:
            return True
        lower_headers = {k.lower(): v for k, v in headers.items()}
        sig = lower_headers.get("x-kuaishou-signature") or lower_headers.get("x-ks-signature")
        return verify_hmac_sha256(raw_body, self._settings.kuaishou_app_secret, sig)

    def parse_webhook(self, payload: dict[str, Any]) -> InboundMessage:
        # Support both Kuaishou-style nested `data` and flat sandbox JSON
        body = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        shop_id = str(body.get("shop_id") or body.get("seller_id") or "").strip()
        buyer_id = str(body.get("buyer_id") or body.get("buyer_open_id") or "").strip()
        content = str(body.get("content") or body.get("text") or "").strip()
        msg_id = body.get("msg_id") or body.get("external_msg_id") or payload.get("event_id")
        order_id = body.get("order_id")
        product_id = body.get("product_id") or body.get("item_id")

        if not shop_id or not buyer_id or not content:
            raise ValueError("Kuaishou webhook requires non-empty shop_id, buyer_id, and content")

        return InboundMessage(
            platform="kuaishou",
            shop_id=shop_id,
            buyer_id=buyer_id,
            external_msg_id=str(msg_id).strip() if msg_id else None,
            content=content,
            order_id=str(order_id).strip() if order_id else None,
            product_id=str(product_id).strip() if product_id else None,
            raw_payload=payload,
        )

    def format_outbound(self, reply: OutboundReply) -> dict[str, Any]:
        return {
            "result": 1,
            "platform": "kuaishou",
            "shop_id": reply.shop_id,
            "buyer_id": reply.buyer_id,
            "conv_id": reply.conv_id,
            "reply": {
                "msg_type": "text",
                "content": reply.reply_text,
            },
            "decision": reply.decision,
            "handoff_ticket_id": reply.handoff_ticket_id,
            "duplicate": reply.duplicate,
            "trace_id": reply.trace_id,
            "metadata": reply.metadata,
        }
