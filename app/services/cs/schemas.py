"""Pydantic schemas for Smart CS chat, conversations, and handoff tickets."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

PlatformLiteral = Literal["kuaishou", "douyin", "web_demo"]
DecisionLiteral = Literal["auto_replied", "handoff", "rejected_handoff", "clarify"]


class CSChatRequest(BaseModel):
    """Buyer inquiry payload for direct chat / web demo testing."""

    shop_id: str = Field(..., min_length=1, max_length=32)
    buyer_id: str = Field(..., min_length=1, max_length=64)
    content: str = Field(..., min_length=1, max_length=4000)
    platform: PlatformLiteral = "web_demo"
    external_msg_id: str | None = Field(default=None, max_length=128)
    order_id: str | None = Field(default=None, max_length=64)
    product_id: str | None = Field(default=None, max_length=64)


class CSChatResponse(BaseModel):
    """Structured Smart CS reply with full telemetry and anti-hallucination metadata."""

    conv_id: str
    shop_id: str
    buyer_id: str
    platform: PlatformLiteral
    reply_text: str
    intent: str
    risk_level: str
    decision: DecisionLiteral
    top_retrieval_score: float = 0.0
    kb_top_score: float = 0.0
    qa_top_score: float = 0.0
    confidence: float = 0.0
    cited_chunk_ids: list[str] = Field(default_factory=list)
    handoff_ticket_id: str | None = None
    handoff_reason: str | None = None
    latency_ms: int = 0
    trace_id: str | None = None
    duplicate: bool = False


class MessageItem(BaseModel):
    """Serialized message entry from a conversation."""

    msg_id: int
    conv_id: str
    role: str
    content: str
    intent: str | None = None
    risk_level: str | None = None
    decision: str | None = None
    top_retrieval_score: float | None = None
    confidence: float | None = None
    cited_chunk_ids: list[str] | None = None
    handoff_reason: str | None = None
    latency_ms: int | None = None
    trace_id: str | None = None
    created_at: datetime


class ConversationSummary(BaseModel):
    """Conversation header with optional recent messages."""

    conv_id: str
    shop_id: str
    platform: str
    buyer_id: str
    status: str
    first_handoff_at: datetime | None = None
    created_at: datetime
    last_message_at: datetime
    messages: list[MessageItem] = Field(default_factory=list)


class ConversationListResponse(BaseModel):
    """Paginated conversation list."""

    total: int
    items: list[ConversationSummary]


class TicketItem(BaseModel):
    """Serialized handoff ticket."""

    ticket_id: str
    conv_id: str
    shop_id: str
    buyer_question: str
    trigger_reason: str
    context_summary: str
    status: str
    human_reply: str | None = None
    kb_promoted: bool
    created_at: datetime
    resolved_at: datetime | None = None


class TicketListResponse(BaseModel):
    """Handoff ticket list response."""

    total: int
    items: list[TicketItem]


class ResolveTicketRequest(BaseModel):
    """Request body for resolving or ignoring a handoff ticket."""

    human_reply: str = Field(..., min_length=1, max_length=2000)
    status: Literal["resolved", "ignored"] = "resolved"


class ResolveTicketResponse(BaseModel):
    """Response after resolving a handoff ticket."""

    ticket: TicketItem
    human_message_recorded: bool = True
