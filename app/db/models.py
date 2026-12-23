"""SQLAlchemy 2.0 ORM models for the 8 core PostgreSQL tables (ecom_copilot)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Use native JSONB on PostgreSQL and standard JSON on other backends (e.g. SQLite tests)
JSONType = JSON().with_variant(JSONB(), "postgresql")
BigIntPK = BigInteger().with_variant(Integer(), "sqlite")


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class Shop(Base):
    """6 Kuaishou / Douyin shops master data."""

    __tablename__ = "shops"

    shop_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Product(Base):
    """Shop products with pricing, inventory, sales, return rates, and specs."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("shop_id", "sku_code", name="uq_products_shop_sku"),
        Index("ix_products_shop_id", "shop_id"),
    )

    product_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    shop_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("shops.shop_id", ondelete="CASCADE"), nullable=False
    )
    sku_code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    cost: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    stock: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sales_7d: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    return_rate_30d: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, default=Decimal("0.0000")
    )
    specs_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    selling_points: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="on_sale")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Order(Base):
    """Simulated buyer orders and logistics tracking nodes."""

    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_orders_shop_id", "shop_id"),
        Index("ix_orders_shop_buyer", "shop_id", "buyer_id"),
    )

    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    shop_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("shops.shop_id", ondelete="CASCADE"), nullable=False
    )
    buyer_id: Mapped[str] = mapped_column(String(64), nullable=False)
    product_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("products.product_id", ondelete="RESTRICT"), nullable=False
    )
    sku_spec: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    pay_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    order_status: Mapped[str] = mapped_column(String(24), nullable=False, default="paid")
    carrier: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    tracking_no: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    logistics_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    after_sales_status: Mapped[str] = mapped_column(String(24), nullable=False, default="none")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class KBDocument(Base):
    """Knowledge base documents and Milvus dual-write sync state.

    Note: shop_id is logically associated without a DB FK so it can store
    both real shop_ids and the special 'GLOBAL' scope without FK conflicts.
    """

    __tablename__ = "kb_documents"
    __table_args__ = (
        Index("ix_kb_documents_shop_id", "shop_id"),
        Index("ix_kb_documents_sync_status", "sync_status"),
    )

    doc_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    shop_id: Mapped[str] = mapped_column(String(32), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sync_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Conversation(Base):
    """Customer service conversation sessions."""

    __tablename__ = "conversations"
    __table_args__ = (
        Index("ix_conversations_shop_buyer_last", "shop_id", "buyer_id", "last_message_at"),
    )

    conv_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    shop_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("shops.shop_id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    buyer_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ai_active")
    first_handoff_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_message_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Message(Base):
    """Customer service message log with AI decision & telemetry columns."""

    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("platform", "external_msg_id", name="uq_messages_platform_ext_id"),
        Index("ix_messages_conv_id", "conv_id"),
        Index("ix_messages_shop_created", "shop_id", "created_at"),
    )

    msg_id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    conv_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversations.conv_id", ondelete="CASCADE"), nullable=False
    )
    shop_id: Mapped[str] = mapped_column(String(32), nullable=False)
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    external_msg_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str | None] = mapped_column(String(32), nullable=True)
    risk_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    decision: Mapped[str | None] = mapped_column(String(24), nullable=True)
    top_retrieval_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    cited_chunk_ids: Mapped[list[str] | None] = mapped_column(JSONType, nullable=True)
    handoff_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class HandoffTicket(Base):
    """Human handoff tickets and QA knowledge flywheel promotion tracking."""

    __tablename__ = "handoff_tickets"
    __table_args__ = (
        Index("ix_handoff_tickets_shop_status", "shop_id", "status"),
        Index("ix_handoff_tickets_promote", "status", "kb_promoted"),
    )

    ticket_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conv_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversations.conv_id", ondelete="CASCADE"), nullable=False
    )
    shop_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("shops.shop_id", ondelete="CASCADE"), nullable=False
    )
    buyer_question: Mapped[str] = mapped_column(Text, nullable=False)
    trigger_reason: Mapped[str] = mapped_column(String(32), nullable=False)
    context_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    human_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    kb_promoted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DailyMetric(Base):
    """Daily customer service and business operations KPI snapshots."""

    __tablename__ = "daily_metrics"
    __table_args__ = (
        UniqueConstraint("metric_date", "shop_id", name="uq_daily_metrics_date_shop"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    metric_date: Mapped[date] = mapped_column(Date, nullable=False)
    shop_id: Mapped[str] = mapped_column(String(32), nullable=False)
    total_inquiries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_auto_replied: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_auto_reply_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_convs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_closed_convs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_closure_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    avg_latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    p95_latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    handoff_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    order_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gmv: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    refund_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    top_pain_points_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
