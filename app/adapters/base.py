"""Base models and abstract interface for e-commerce platform adapters."""

import hashlib
import hmac
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, Field

PlatformName = Literal["kuaishou", "douyin", "web_demo"]


class InboundMessage(BaseModel):
    """Normalized buyer message across Kuaishou, Douyin, and Web Demo."""

    platform: PlatformName
    shop_id: str = Field(..., min_length=1, max_length=32)
    buyer_id: str = Field(..., min_length=1, max_length=64)
    external_msg_id: str | None = Field(default=None, max_length=128)
    content: str = Field(..., min_length=1, max_length=4000)
    order_id: str | None = Field(default=None, max_length=64)
    product_id: str | None = Field(default=None, max_length=64)
    raw_payload: dict[str, Any] = Field(default_factory=dict)


class OutboundReply(BaseModel):
    """Normalized AI/system reply ready to be formatted back to the platform."""

    platform: PlatformName
    shop_id: str
    buyer_id: str
    conv_id: str
    reply_text: str
    decision: str
    handoff_ticket_id: str | None = None
    duplicate: bool = False
    trace_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


def verify_hmac_sha256(raw_body: bytes, secret: str, provided_signature: str | None) -> bool:
    """Constant-time HMAC-SHA256 hex digest verification."""
    if not secret or not provided_signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    cleaned = provided_signature.strip().lower()
    if cleaned.startswith("sha256="):
        cleaned = cleaned[7:]
    return hmac.compare_digest(expected, cleaned)


class PlatformAdapter(ABC):
    """Abstract adapter for platform webhook signature verification and translation."""

    platform: PlatformName

    @abstractmethod
    def verify_signature(self, raw_body: bytes, headers: Mapping[str, str]) -> bool:
        """Verify inbound webhook signature (bypassed when sandbox mode is enabled)."""

    @abstractmethod
    def parse_webhook(self, payload: dict[str, Any]) -> InboundMessage:
        """Normalize platform-specific webhook payload into InboundMessage."""

    @abstractmethod
    def format_outbound(self, reply: OutboundReply) -> dict[str, Any]:
        """Format OutboundReply into platform-specific webhook response body."""
