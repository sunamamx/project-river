"""Conversation query and handoff ticket resolution service."""

import logging
from datetime import UTC, datetime

from sqlalchemy import desc, func, select

from app.core.container import AppContainer
from app.db.models import Conversation, HandoffTicket, Message
from app.services.cs.schemas import (
    ConversationListResponse,
    ConversationSummary,
    MessageItem,
    ResolveTicketResponse,
    TicketItem,
    TicketListResponse,
)

logger = logging.getLogger(__name__)


class TicketNotFoundError(ValueError):
    """Raised when a handoff ticket does not exist."""


class TicketAlreadyResolvedError(ValueError):
    """Raised when attempting to resolve a ticket that is no longer open."""


class TicketService:
    """Manages handoff tickets and conversation history queries."""

    def __init__(self, container: AppContainer) -> None:
        self._container = container

    async def list_conversations(
        self,
        *,
        shop_id: str | None = None,
        buyer_id: str | None = None,
        status: str | None = None,
        limit: int = 20,
        include_messages: bool = True,
    ) -> ConversationListResponse:
        async with self._container.postgres.session() as session:
            base_stmt = select(Conversation)
            count_stmt = select(func.count()).select_from(Conversation)
            if shop_id:
                base_stmt = base_stmt.where(Conversation.shop_id == shop_id)
                count_stmt = count_stmt.where(Conversation.shop_id == shop_id)
            if buyer_id:
                base_stmt = base_stmt.where(Conversation.buyer_id == buyer_id)
                count_stmt = count_stmt.where(Conversation.buyer_id == buyer_id)
            if status:
                base_stmt = base_stmt.where(Conversation.status == status)
                count_stmt = count_stmt.where(Conversation.status == status)

            total = int((await session.execute(count_stmt)).scalar_one() or 0)
            convs = list(
                (
                    await session.execute(
                        base_stmt.order_by(desc(Conversation.last_message_at)).limit(limit)
                    )
                )
                .scalars()
                .all()
            )

            items: list[ConversationSummary] = []
            for c in convs:
                msg_items: list[MessageItem] = []
                if include_messages:
                    m_stmt = (
                        select(Message)
                        .where(Message.conv_id == c.conv_id)
                        .order_by(Message.msg_id.asc())
                        .limit(50)
                    )
                    msgs = list((await session.execute(m_stmt)).scalars().all())
                    msg_items = [
                        MessageItem(
                            msg_id=m.msg_id,
                            conv_id=m.conv_id,
                            role=m.role,
                            content=m.content,
                            intent=m.intent,
                            risk_level=m.risk_level,
                            decision=m.decision,
                            top_retrieval_score=m.top_retrieval_score,
                            confidence=m.confidence,
                            cited_chunk_ids=m.cited_chunk_ids,
                            handoff_reason=m.handoff_reason,
                            latency_ms=m.latency_ms,
                            trace_id=m.trace_id,
                            created_at=m.created_at,
                        )
                        for m in msgs
                    ]
                items.append(
                    ConversationSummary(
                        conv_id=c.conv_id,
                        shop_id=c.shop_id,
                        platform=c.platform,
                        buyer_id=c.buyer_id,
                        status=c.status,
                        first_handoff_at=c.first_handoff_at,
                        created_at=c.created_at,
                        last_message_at=c.last_message_at,
                        messages=msg_items,
                    )
                )

        return ConversationListResponse(total=total, items=items)

    async def list_tickets(
        self,
        *,
        shop_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> TicketListResponse:
        async with self._container.postgres.session() as session:
            base_stmt = select(HandoffTicket)
            count_stmt = select(func.count()).select_from(HandoffTicket)
            if shop_id:
                base_stmt = base_stmt.where(HandoffTicket.shop_id == shop_id)
                count_stmt = count_stmt.where(HandoffTicket.shop_id == shop_id)
            if status:
                base_stmt = base_stmt.where(HandoffTicket.status == status)
                count_stmt = count_stmt.where(HandoffTicket.status == status)

            total = int((await session.execute(count_stmt)).scalar_one() or 0)
            rows = list(
                (
                    await session.execute(
                        base_stmt.order_by(desc(HandoffTicket.created_at)).limit(limit)
                    )
                )
                .scalars()
                .all()
            )

        return TicketListResponse(total=total, items=[self._to_item(r) for r in rows])

    async def resolve_ticket(
        self,
        *,
        ticket_id: str,
        human_reply: str,
        status: str = "resolved",
    ) -> ResolveTicketResponse:
        now = datetime.now(UTC)
        conv_shop_id: str | None = None
        conv_buyer_id: str | None = None
        async with self._container.postgres.session() as session:
            ticket = await session.get(HandoffTicket, ticket_id)
            if ticket is None:
                raise TicketNotFoundError(f"Ticket not found: {ticket_id!r}")
            if ticket.status != "open":
                raise TicketAlreadyResolvedError(
                    f"Ticket {ticket_id!r} is already {ticket.status!r}"
                )

            ticket.human_reply = human_reply.strip()
            ticket.status = status
            ticket.resolved_at = now

            human_recorded = False
            conv = await session.get(Conversation, ticket.conv_id)
            if conv is not None:
                conv_shop_id = conv.shop_id
                conv_buyer_id = conv.buyer_id
                conv.last_message_at = now
                if status == "resolved":
                    human_msg = Message(
                        conv_id=conv.conv_id,
                        shop_id=conv.shop_id,
                        platform=conv.platform,
                        external_msg_id=None,
                        role="human",
                        content=ticket.human_reply,
                        created_at=now,
                    )
                    session.add(human_msg)
                    human_recorded = True

            await session.commit()
            await session.refresh(ticket)

        if human_recorded and conv_shop_id and conv_buyer_id:
            try:
                await self._container.redis.delete_key("sess", conv_shop_id, conv_buyer_id)
            except Exception as exc:
                logger.warning("Failed to invalidate Redis session cache after resolve: %s", exc)

        return ResolveTicketResponse(
            ticket=self._to_item(ticket),
            human_message_recorded=human_recorded,
        )

    @staticmethod
    def _to_item(ticket: HandoffTicket) -> TicketItem:
        return TicketItem(
            ticket_id=ticket.ticket_id,
            conv_id=ticket.conv_id,
            shop_id=ticket.shop_id,
            buyer_question=ticket.buyer_question,
            trigger_reason=ticket.trigger_reason,
            context_summary=ticket.context_summary,
            status=ticket.status,
            human_reply=ticket.human_reply,
            kb_promoted=ticket.kb_promoted,
            created_at=ticket.created_at,
            resolved_at=ticket.resolved_at,
        )
