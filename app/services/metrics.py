"""Real-time customer service & shop operations KPI aggregation service."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.container import AppContainer
from app.db.models import Conversation, HandoffTicket, Message, Product, Shop


class ShopOverviewItem(BaseModel):
    shop_id: str
    name: str
    platform: str
    category: str
    product_count: int = 0
    low_stock_count: int = 0
    sales_7d_total: int = 0
    inquiries: int = 0
    ai_auto_replied: int = 0
    ai_auto_reply_rate: float = 0.0
    open_tickets: int = 0


class MetricsOverviewResponse(BaseModel):
    days: int
    shop_id: str | None = None
    total_inquiries: int = 0
    ai_auto_replied: int = 0
    ai_auto_reply_rate: float = 0.0
    total_convs: int = 0
    ai_closed_convs: int = 0
    ai_closure_rate: float = 0.0
    avg_latency_ms: int = 0
    p50_latency_ms: int = 0
    p95_latency_ms: int = 0
    handoff_count: int = 0
    open_tickets: int = 0
    resolved_tickets: int = 0
    top_handoff_reasons: list[dict[str, Any]] = Field(default_factory=list)
    shops: list[ShopOverviewItem] = Field(default_factory=list)


def _percentile_int(values: list[int], pct: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * pct))))
    return ordered[idx]


class MetricsService:
    """Aggregates real-time CS quality KPIs and 6-shop operational summaries from PG."""

    def __init__(self, container: AppContainer) -> None:
        self._container = container

    async def get_overview(
        self,
        *,
        days: int = 7,
        shop_id: str | None = None,
        low_stock_threshold: int = 30,
    ) -> MetricsOverviewResponse:
        since = datetime.now(UTC) - timedelta(days=max(1, days))

        async with self._container.postgres.session() as session:
            shop_stmt = select(Shop).order_by(Shop.shop_id)
            if shop_id:
                shop_stmt = shop_stmt.where(Shop.shop_id == shop_id)
            shops = list((await session.execute(shop_stmt)).scalars().all())

            prod_stmt = select(Product)
            if shop_id:
                prod_stmt = prod_stmt.where(Product.shop_id == shop_id)
            products = list((await session.execute(prod_stmt)).scalars().all())

            msg_stmt = select(Message).where(
                Message.role == "ai",
                Message.created_at >= since,
            )
            if shop_id:
                msg_stmt = msg_stmt.where(Message.shop_id == shop_id)
            ai_messages = list((await session.execute(msg_stmt)).scalars().all())

            conv_stmt = select(Conversation).where(Conversation.created_at >= since)
            if shop_id:
                conv_stmt = conv_stmt.where(Conversation.shop_id == shop_id)
            convs = list((await session.execute(conv_stmt)).scalars().all())

            ticket_stmt = select(HandoffTicket).where(HandoffTicket.created_at >= since)
            if shop_id:
                ticket_stmt = ticket_stmt.where(HandoffTicket.shop_id == shop_id)
            tickets = list((await session.execute(ticket_stmt)).scalars().all())

        total_inquiries = len(ai_messages)
        ai_auto_replied = sum(
            1 for m in ai_messages if m.decision in ("auto_replied", "clarify")
        )
        ai_auto_reply_rate = (
            round(ai_auto_replied / total_inquiries, 4) if total_inquiries else 0.0
        )

        total_convs = len(convs)
        ai_closed_convs = sum(
            1 for c in convs if c.first_handoff_at is None and c.status != "handed_off"
        )
        ai_closure_rate = round(ai_closed_convs / total_convs, 4) if total_convs else 0.0

        latencies = [int(m.latency_ms) for m in ai_messages if m.latency_ms is not None]
        avg_latency_ms = int(round(sum(latencies) / len(latencies))) if latencies else 0
        p50_latency_ms = _percentile_int(latencies, 0.50)
        p95_latency_ms = _percentile_int(latencies, 0.95)

        handoff_count = sum(
            1 for m in ai_messages if m.decision in ("handoff", "rejected_handoff")
        )
        open_tickets = sum(1 for t in tickets if t.status == "open")
        resolved_tickets = sum(1 for t in tickets if t.status == "resolved")

        reason_counter = Counter(
            m.handoff_reason or "unknown"
            for m in ai_messages
            if m.decision in ("handoff", "rejected_handoff")
        )
        top_handoff_reasons = [
            {"reason": reason, "count": count}
            for reason, count in reason_counter.most_common(5)
        ]

        # Per-shop rollups
        prods_by_shop: dict[str, list[Product]] = {}
        for p in products:
            prods_by_shop.setdefault(p.shop_id, []).append(p)

        msgs_by_shop: dict[str, list[Message]] = {}
        for m in ai_messages:
            msgs_by_shop.setdefault(m.shop_id, []).append(m)

        open_tickets_by_shop = Counter(t.shop_id for t in tickets if t.status == "open")

        shop_items: list[ShopOverviewItem] = []
        for s in shops:
            s_prods = prods_by_shop.get(s.shop_id, [])
            s_msgs = msgs_by_shop.get(s.shop_id, [])
            s_auto = sum(1 for m in s_msgs if m.decision in ("auto_replied", "clarify"))
            s_rate = round(s_auto / len(s_msgs), 4) if s_msgs else 0.0
            shop_items.append(
                ShopOverviewItem(
                    shop_id=s.shop_id,
                    name=s.name,
                    platform=s.platform,
                    category=s.category,
                    product_count=len(s_prods),
                    low_stock_count=sum(1 for p in s_prods if p.stock < low_stock_threshold),
                    sales_7d_total=sum(p.sales_7d for p in s_prods),
                    inquiries=len(s_msgs),
                    ai_auto_replied=s_auto,
                    ai_auto_reply_rate=s_rate,
                    open_tickets=open_tickets_by_shop.get(s.shop_id, 0),
                )
            )

        return MetricsOverviewResponse(
            days=days,
            shop_id=shop_id,
            total_inquiries=total_inquiries,
            ai_auto_replied=ai_auto_replied,
            ai_auto_reply_rate=ai_auto_reply_rate,
            total_convs=total_convs,
            ai_closed_convs=ai_closed_convs,
            ai_closure_rate=ai_closure_rate,
            avg_latency_ms=avg_latency_ms,
            p50_latency_ms=p50_latency_ms,
            p95_latency_ms=p95_latency_ms,
            handoff_count=handoff_count,
            open_tickets=open_tickets,
            resolved_tickets=resolved_tickets,
            top_handoff_reasons=top_handoff_reasons,
            shops=shop_items,
        )
