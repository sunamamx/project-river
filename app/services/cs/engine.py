"""Smart Customer Service 4-layer anti-hallucination engine."""

import asyncio
import json
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError

from app.adapters.base import InboundMessage
from app.core.container import AppContainer
from app.db.models import Conversation, HandoffTicket, Message, Order, Product, Shop
from app.services.cs.prompts import build_cs_messages
from app.services.cs.rules import (
    VALID_INTENTS,
    evaluate_gate1,
    extract_order_id,
    find_forbidden_promise,
    is_specific_order_query,
)
from app.services.cs.schemas import CSChatResponse
from app.services.kb.sync import KBSyncService

logger = logging.getLogger(__name__)

SESSION_CACHE_TTL_SECONDS = 7200  # 2 hours
IDEMPOTENCY_TTL_SECONDS = 86400  # 24 hours
MAX_SESSION_MESSAGES = 12  # 6 turns (buyer + ai)

HANDOFF_TEMPLATES: dict[str, str] = {
    "user_requested": (
        "好的，正在为您转接本店专属人工客服，请稍候片刻，人工客服马上为您处理。"
    ),
    "high_risk_rule": (
        "非常抱歉给您带来不便，您反馈的问题需要专人核实处理，"
        "我已第一时间为您转接人工客服并生成优先工单，请稍候。"
    ),
    "low_retrieval_score": (
        "抱歉，这个问题目前暂无明确的商品或规则依据，为了避免给您提供不准确的信息，"
        "我已为您转接人工客服核实后回复您。"
    ),
    "low_confidence": (
        "抱歉，为确保信息准确无误，这个问题我已为您转接人工客服进一步核实，请稍候。"
    ),
    "forbidden_promise": "为确保给您最准确的承诺与方案，我已为您转接人工客服一对一确认，请稍候。",
    "llm_error": "当前咨询人数较多，为不耽误您的时间，我已为您转接人工客服处理，请稍候。",
}

CLARIFY_MISSING_ORDER_REPLY = (
    "您好，我暂未在本店查到对应的订单记录。麻烦您提供一下准确的订单编号"
    "（例如 KS/DY 或 ORD- 开头的单号），我马上为您查询最新发货和物流进度。"
)

GREETING_REPLY = "您好！欢迎光临，请问有什么商品尺码、发货物流或售后问题可以帮您？"


class ShopNotFoundError(ValueError):
    """Raised when the requested shop_id does not exist in PostgreSQL."""


class RateLimitExceededError(RuntimeError):
    """Raised when a buyer exceeds the configured per-minute inquiry rate limit."""


class SmartCSEngine:
    """Orchestrates the 4-layer anti-hallucination customer service pipeline."""

    def __init__(
        self,
        container: AppContainer,
        kb_sync: KBSyncService | None = None,
    ) -> None:
        self._container = container
        self._kb_sync = kb_sync or KBSyncService(container)

    async def handle_message(self, inbound: InboundMessage) -> CSChatResponse:
        """Process a single normalized buyer message end-to-end."""
        start = time.perf_counter()

        # 1. Verify shop exists
        shop = await self._get_shop(inbound.shop_id)
        if shop is None:
            raise ShopNotFoundError(f"Unknown shop_id: {inbound.shop_id!r}")

        # 2. Per-buyer rate limit (Redis ecom:rate:{shop_id}:{buyer_id}, 60s window)
        await self._check_rate_limit(inbound.shop_id, inbound.buyer_id)

        # 3. Idempotency check (Redis NX + PG fallback)
        idem_acquired = False
        if inbound.external_msg_id:
            dup_resp, idem_acquired = await self._check_idempotency(inbound)
            if dup_resp is not None:
                return dup_resp

        try:
            return await self._process_message(inbound, start=start, shop=shop)
        except Exception:
            if idem_acquired and inbound.external_msg_id:
                try:
                    await self._container.redis.delete_key(
                        "idem", inbound.platform, inbound.external_msg_id
                    )
                except Exception as rollback_exc:
                    logger.warning("Redis idempotency rollback failed: %s", rollback_exc)
            raise

    async def _process_message(
        self,
        inbound: InboundMessage,
        *,
        start: float,
        shop: Shop,
    ) -> CSChatResponse:
        settings = self._container.settings
        # 4. Load or create active conversation + recent session history
        conv = await self._get_or_create_conversation(inbound)
        history = await self._load_session_history(
            conv.conv_id, inbound.shop_id, inbound.buyer_id
        )

        # 5. Gate 1: deterministic hard rules (0 LLM, 0 Milvus)
        gate1 = evaluate_gate1(inbound.content)
        if gate1.action == "greeting":
            return await self._finalize_and_persist(
                inbound=inbound,
                conv=conv,
                history=history,
                reply_text=GREETING_REPLY,
                intent="chitchat_other",
                risk_level="LOW",
                decision="auto_replied",
                kb_top_score=0.0,
                qa_top_score=0.0,
                confidence=1.0,
                cited_chunk_ids=[],
                handoff_reason=None,
                create_ticket=False,
                start_time=start,
            )

        if gate1.action == "handoff":
            reason = gate1.trigger_reason or "high_risk_rule"
            return await self._finalize_and_persist(
                inbound=inbound,
                conv=conv,
                history=history,
                reply_text=HANDOFF_TEMPLATES.get(reason, HANDOFF_TEMPLATES["high_risk_rule"]),
                intent=gate1.intent,
                risk_level=gate1.risk_level,
                decision="handoff",
                kb_top_score=0.0,
                qa_top_score=0.0,
                confidence=1.0,
                cited_chunk_ids=[],
                handoff_reason=reason,
                create_ticket=True,
                start_time=start,
            )

        # 6. Parallel PG fact lookup (orders + products) & Milvus dual-collection search
        extracted_order_id = inbound.order_id or extract_order_id(inbound.content)
        order_query = is_specific_order_query(inbound.content, explicit_order_id=inbound.order_id)

        orders, products, search_res = await asyncio.gather(
            self._lookup_orders(
                shop_id=inbound.shop_id,
                buyer_id=inbound.buyer_id,
                order_id=extracted_order_id,
            ),
            self._lookup_products(
                shop_id=inbound.shop_id,
                product_id=inbound.product_id,
            ),
            self._safe_kb_search(query=inbound.content, shop_id=inbound.shop_id),
        )

        kb_hits: list[dict[str, Any]] = search_res.get("kb_hits", [])
        qa_hits: list[dict[str, Any]] = search_res.get("qa_hits", [])
        kb_top_score = max((float(h.get("score", 0.0)) for h in kb_hits), default=0.0)
        qa_top_score = max((float(h.get("score", 0.0)) for h in qa_hits), default=0.0)

        # 7. Gate 2: Fact existence gate (order / dispute)
        if order_query and any(o.get("after_sales_status") == "dispute" for o in orders):
            return await self._finalize_and_persist(
                inbound=inbound,
                conv=conv,
                history=history,
                reply_text=HANDOFF_TEMPLATES["high_risk_rule"],
                intent="order_issue",
                risk_level="HIGH",
                decision="handoff",
                kb_top_score=kb_top_score,
                qa_top_score=qa_top_score,
                confidence=1.0,
                cited_chunk_ids=[],
                handoff_reason="high_risk_rule",
                create_ticket=True,
                start_time=start,
            )

        if order_query and not orders:
            return await self._finalize_and_persist(
                inbound=inbound,
                conv=conv,
                history=history,
                reply_text=CLARIFY_MISSING_ORDER_REPLY,
                intent="logistics",
                risk_level="LOW",
                decision="clarify",
                kb_top_score=kb_top_score,
                qa_top_score=qa_top_score,
                confidence=1.0,
                cited_chunk_ids=[],
                handoff_reason="missing_order",
                create_ticket=False,
                start_time=start,
            )

        # 8. Gate 3: Dual-collection similarity gate
        kb_passed = kb_top_score >= settings.cs_kb_threshold
        qa_passed = qa_top_score >= settings.cs_qa_memory_threshold
        has_order_fact = order_query and bool(orders)
        has_explicit_product_fact = bool(inbound.product_id and products)

        if not kb_passed and not qa_passed and not has_order_fact and not has_explicit_product_fact:
            return await self._finalize_and_persist(
                inbound=inbound,
                conv=conv,
                history=history,
                reply_text=HANDOFF_TEMPLATES["low_retrieval_score"],
                intent="chitchat_other",
                risk_level="MEDIUM",
                decision="rejected_handoff",
                kb_top_score=kb_top_score,
                qa_top_score=qa_top_score,
                confidence=0.0,
                cited_chunk_ids=[],
                handoff_reason="low_retrieval_score",
                create_ticket=True,
                start_time=start,
            )

        # 9. Gate 4: Single constrained LLM JSON generation + post-validation
        filtered_kb = [h for h in kb_hits if float(h.get("score", 0.0)) >= settings.cs_kb_threshold]
        filtered_qa = [
            h for h in qa_hits if float(h.get("score", 0.0)) >= settings.cs_qa_memory_threshold
        ]
        # Provide top hits if threshold only passed via real-time PG facts
        prompt_kb = filtered_kb if filtered_kb else kb_hits[:2]
        prompt_qa = filtered_qa

        valid_evidence_ids = {str(h["chunk_id"]) for h in prompt_kb if h.get("chunk_id")} | {
            str(h["qa_id"]) for h in prompt_qa if h.get("qa_id")
        }

        prompt_messages = build_cs_messages(
            shop_name=shop.name,
            platform=inbound.platform,
            buyer_message=inbound.content,
            history=history,
            kb_hits=prompt_kb,
            qa_hits=prompt_qa,
            orders=orders if order_query else [],
            products=products if has_explicit_product_fact else products[:5],
        )

        try:
            llm_raw = await self._container.llm.chat_json(
                prompt_messages, temperature=0.1, max_tokens=768
            )
        except Exception as exc:
            logger.warning("Gate 4 LLM call failed, degrading to handoff: %s", exc)
            return await self._finalize_and_persist(
                inbound=inbound,
                conv=conv,
                history=history,
                reply_text=HANDOFF_TEMPLATES["llm_error"],
                intent="chitchat_other",
                risk_level="MEDIUM",
                decision="handoff",
                kb_top_score=kb_top_score,
                qa_top_score=qa_top_score,
                confidence=0.0,
                cited_chunk_ids=[],
                handoff_reason="llm_error",
                create_ticket=True,
                start_time=start,
            )

        intent = str(llm_raw.get("intent") or "chitchat_other").strip()
        if intent not in VALID_INTENTS:
            intent = "chitchat_other"
        answer = str(llm_raw.get("answer") or "").strip()
        try:
            confidence = max(0.0, min(1.0, float(llm_raw.get("confidence", 0.0))))
        except (TypeError, ValueError):
            confidence = 0.0
        need_handoff = bool(llm_raw.get("need_handoff", False))
        llm_handoff_reason = llm_raw.get("handoff_reason")
        raw_cited = llm_raw.get("cited_chunk_ids") or []
        cited_chunk_ids = [
            str(cid) for cid in raw_cited if isinstance(cid, str) and cid in valid_evidence_ids
        ]

        # Post-validation checks
        risk_level = (
            "HIGH"
            if intent == "complaint_bargain"
            else "MEDIUM"
            if intent in ("promotion", "order_issue", "chitchat_other")
            else "LOW"
        )
        downgrade_reason: str | None = None
        if need_handoff:
            downgrade_reason = str(llm_handoff_reason or "low_confidence")[:64]
        elif not answer:
            downgrade_reason = "low_confidence"
        elif confidence < settings.cs_confidence_threshold:
            downgrade_reason = "low_confidence"
        elif (not has_order_fact and not has_explicit_product_fact) and not cited_chunk_ids:
            downgrade_reason = "low_confidence"
        elif find_forbidden_promise(answer) is not None:
            downgrade_reason = "forbidden_promise"

        if downgrade_reason is not None:
            fallback_text = HANDOFF_TEMPLATES.get(
                downgrade_reason, HANDOFF_TEMPLATES["low_confidence"]
            )
            decision = "rejected_handoff" if downgrade_reason == "low_confidence" else "handoff"
            return await self._finalize_and_persist(
                inbound=inbound,
                conv=conv,
                history=history,
                reply_text=fallback_text,
                intent=intent,
                risk_level=risk_level,
                decision=decision,
                kb_top_score=kb_top_score,
                qa_top_score=qa_top_score,
                confidence=confidence,
                cited_chunk_ids=cited_chunk_ids,
                handoff_reason=downgrade_reason,
                create_ticket=True,
                start_time=start,
            )

        return await self._finalize_and_persist(
            inbound=inbound,
            conv=conv,
            history=history,
            reply_text=answer,
            intent=intent,
            risk_level=risk_level,
            decision="auto_replied",
            kb_top_score=kb_top_score,
            qa_top_score=qa_top_score,
            confidence=confidence,
            cited_chunk_ids=cited_chunk_ids,
            handoff_reason=None,
            create_ticket=False,
            start_time=start,
        )

    async def _get_shop(self, shop_id: str) -> Shop | None:
        async with self._container.postgres.session() as session:
            return await session.get(Shop, shop_id)

    async def _check_rate_limit(self, shop_id: str, buyer_id: str) -> None:
        limit = self._container.settings.cs_rate_limit_per_min
        try:
            count = await self._container.redis.incr_with_ttl(
                "rate", shop_id, buyer_id, ttl_seconds=60
            )
        except Exception as exc:
            logger.warning("Redis rate limit check failed (degrading to allow): %s", exc)
            return
        if count > limit:
            raise RateLimitExceededError(
                f"Buyer {buyer_id} exceeded rate limit ({limit}/min) on shop {shop_id}"
            )

    async def _check_idempotency(
        self, inbound: InboundMessage
    ) -> tuple[CSChatResponse | None, bool]:
        ext_id = inbound.external_msg_id
        if not ext_id:
            return None, False

        # Fast path: Redis SET NX EX
        redis_acquired = False
        redis_failed = False
        try:
            redis_acquired = await self._container.redis.set_if_absent(
                "idem",
                inbound.platform,
                ext_id,
                value="1",
                ttl_seconds=IDEMPOTENCY_TTL_SECONDS,
            )
        except Exception as exc:
            redis_failed = True
            logger.warning("Redis idempotency check failed, falling back to PG: %s", exc)

        # Always verify against PG when Redis says duplicate (or on Redis fallback)
        if not redis_acquired and not redis_failed:
            existing = await self._find_duplicate_response(inbound)
            if existing is not None:
                return existing, False
            return (
                CSChatResponse(
                    conv_id="",
                    shop_id=inbound.shop_id,
                    buyer_id=inbound.buyer_id,
                    platform=inbound.platform,
                    reply_text="该消息已收到，请勿重复发送。",
                    intent="chitchat_other",
                    risk_level="LOW",
                    decision="auto_replied",
                    duplicate=True,
                ),
                False,
            )

        existing = await self._find_duplicate_response(inbound)
        if existing is not None:
            return existing, False
        return None, redis_acquired

    async def _find_duplicate_response(self, inbound: InboundMessage) -> CSChatResponse | None:
        if not inbound.external_msg_id:
            return None
        async with self._container.postgres.session() as session:
            stmt = select(Message).where(
                Message.platform == inbound.platform,
                Message.external_msg_id == inbound.external_msg_id,
            )
            buyer_msg = (await session.execute(stmt)).scalar_one_or_none()
            if buyer_msg is None:
                return None

            reply_stmt = (
                select(Message)
                .where(
                    Message.conv_id == buyer_msg.conv_id,
                    Message.msg_id > buyer_msg.msg_id,
                    Message.role != "buyer",
                )
                .order_by(Message.msg_id.asc())
                .limit(1)
            )
            reply_msg = (await session.execute(reply_stmt)).scalar_one_or_none()

        return CSChatResponse(
            conv_id=buyer_msg.conv_id,
            shop_id=buyer_msg.shop_id,
            buyer_id=inbound.buyer_id,
            platform=inbound.platform,
            reply_text=reply_msg.content if reply_msg else "该消息已处理，请勿重复发送。",
            intent=(reply_msg.intent if reply_msg and reply_msg.intent else "chitchat_other"),
            risk_level=(reply_msg.risk_level if reply_msg and reply_msg.risk_level else "LOW"),
            decision=(
                reply_msg.decision
                if reply_msg
                and reply_msg.decision
                in ("auto_replied", "handoff", "rejected_handoff", "clarify")
                else "auto_replied"
            ),
            top_retrieval_score=float(reply_msg.top_retrieval_score or 0.0) if reply_msg else 0.0,
            confidence=float(reply_msg.confidence or 0.0) if reply_msg else 0.0,
            cited_chunk_ids=list(reply_msg.cited_chunk_ids or []) if reply_msg else [],
            handoff_reason=reply_msg.handoff_reason if reply_msg else None,
            latency_ms=int(reply_msg.latency_ms or 0) if reply_msg else 0,
            trace_id=reply_msg.trace_id if reply_msg else None,
            duplicate=True,
        )

    async def _get_or_create_conversation(self, inbound: InboundMessage) -> Conversation:
        async with self._container.postgres.session() as session:
            stmt = (
                select(Conversation)
                .where(
                    Conversation.shop_id == inbound.shop_id,
                    Conversation.buyer_id == inbound.buyer_id,
                    Conversation.status != "closed",
                )
                .order_by(desc(Conversation.last_message_at))
                .limit(1)
            )
            conv = (await session.execute(stmt)).scalar_one_or_none()
            if conv is not None:
                return conv

            now = datetime.now(UTC)
            conv = Conversation(
                conv_id=f"conv_{uuid.uuid4().hex[:16]}",
                shop_id=inbound.shop_id,
                platform=inbound.platform,
                buyer_id=inbound.buyer_id,
                status="ai_active",
                created_at=now,
                last_message_at=now,
            )
            session.add(conv)
            await session.commit()
            await session.refresh(conv)
            return conv

    async def _load_session_history(
        self, conv_id: str, shop_id: str, buyer_id: str
    ) -> list[dict[str, str]]:
        try:
            cached = await self._container.redis.get_value("sess", shop_id, buyer_id)
            if cached:
                parsed = json.loads(cached)
                if isinstance(parsed, list):
                    return parsed[-MAX_SESSION_MESSAGES:]
        except Exception as exc:
            logger.warning("Redis session load failed, falling back to PG: %s", exc)

        async with self._container.postgres.session() as session:
            stmt = (
                select(Message)
                .where(Message.conv_id == conv_id)
                .order_by(desc(Message.msg_id))
                .limit(MAX_SESSION_MESSAGES)
            )
            rows = list((await session.execute(stmt)).scalars().all())
            rows.reverse()
            return [{"role": r.role, "content": r.content} for r in rows]

    async def _save_session_history(
        self,
        shop_id: str,
        buyer_id: str,
        history: list[dict[str, str]],
        buyer_content: str,
        reply_text: str,
    ) -> None:
        updated = [
            *history,
            {"role": "buyer", "content": buyer_content},
            {"role": "ai", "content": reply_text},
        ][-MAX_SESSION_MESSAGES:]
        try:
            await self._container.redis.set_value(
                "sess",
                shop_id,
                buyer_id,
                value=json.dumps(updated, ensure_ascii=False),
                ttl_seconds=SESSION_CACHE_TTL_SECONDS,
            )
        except Exception as exc:
            logger.warning("Redis session save failed: %s", exc)

    async def _lookup_orders(
        self, *, shop_id: str, buyer_id: str, order_id: str | None
    ) -> list[dict[str, Any]]:
        async with self._container.postgres.session() as session:
            if order_id:
                stmt = select(Order).where(
                    Order.shop_id == shop_id,
                    Order.buyer_id == buyer_id,
                    Order.order_id == order_id,
                )
            else:
                stmt = (
                    select(Order)
                    .where(Order.shop_id == shop_id, Order.buyer_id == buyer_id)
                    .order_by(desc(Order.created_at))
                    .limit(3)
                )
            rows = list((await session.execute(stmt)).scalars().all())

        return [
            {
                "order_id": o.order_id,
                "product_id": o.product_id,
                "sku_spec": o.sku_spec,
                "quantity": o.quantity,
                "pay_amount": str(o.pay_amount),
                "order_status": o.order_status,
                "carrier": o.carrier,
                "tracking_no": o.tracking_no,
                "logistics": o.logistics_json[-3:] if o.logistics_json else [],
                "after_sales_status": o.after_sales_status,
            }
            for o in rows
        ]

    async def _lookup_products(
        self, *, shop_id: str, product_id: str | None
    ) -> list[dict[str, Any]]:
        async with self._container.postgres.session() as session:
            if product_id:
                stmt = select(Product).where(
                    Product.shop_id == shop_id,
                    Product.product_id == product_id,
                )
            else:
                stmt = (
                    select(Product)
                    .where(Product.shop_id == shop_id)
                    .order_by(desc(Product.sales_7d))
                    .limit(10)
                )
            rows = list((await session.execute(stmt)).scalars().all())

        return [
            {
                "product_id": p.product_id,
                "title": p.title,
                "category": p.category,
                "price": str(p.price),
                "stock": p.stock,
                "status": p.status,
                "specs": p.specs_json,
            }
            for p in rows
        ]

    async def _safe_kb_search(self, *, query: str, shop_id: str) -> dict[str, Any]:
        try:
            return await self._kb_sync.search(
                query=query,
                shop_id=shop_id,
                top_k=5,
                include_global=True,
                include_qa_memory=True,
                qa_top_k=2,
            )
        except Exception as exc:
            logger.warning("KB search failed (degrading to empty hits): %s", exc)
            return {"kb_hits": [], "qa_hits": [], "latency_ms": 0.0}

    async def _finalize_and_persist(
        self,
        *,
        inbound: InboundMessage,
        conv: Conversation,
        history: list[dict[str, str]],
        reply_text: str,
        intent: str,
        risk_level: str,
        decision: str,
        kb_top_score: float,
        qa_top_score: float,
        confidence: float,
        cited_chunk_ids: list[str],
        handoff_reason: str | None,
        create_ticket: bool,
        start_time: float,
    ) -> CSChatResponse:
        latency_ms = int(round((time.perf_counter() - start_time) * 1000))
        top_score = round(max(kb_top_score, qa_top_score), 4)

        trace_id = self._container.langfuse.record_trace(
            name="smart_cs_reply",
            input_data={
                "shop_id": inbound.shop_id,
                "platform": inbound.platform,
                "buyer_id": inbound.buyer_id,
                "content": inbound.content,
            },
            output_data={
                "reply_text": reply_text,
                "decision": decision,
                "intent": intent,
            },
            metadata={
                "shop_id": inbound.shop_id,
                "intent": intent,
                "risk_level": risk_level,
                "decision": decision,
                "kb_top_score": round(kb_top_score, 4),
                "qa_top_score": round(qa_top_score, 4),
                "confidence": round(confidence, 4),
                "handoff_reason": handoff_reason,
                "latency_ms": latency_ms,
            },
            tags=[inbound.platform, inbound.shop_id, decision],
        )

        ticket_id: str | None = None
        now = datetime.now(UTC)

        try:
            async with self._container.postgres.session() as session:
                db_conv = await session.get(Conversation, conv.conv_id)
                if db_conv is not None:
                    db_conv.last_message_at = now
                    if create_ticket:
                        db_conv.status = "handoff"
                        if db_conv.first_handoff_at is None:
                            db_conv.first_handoff_at = now

                buyer_msg = Message(
                    conv_id=conv.conv_id,
                    shop_id=inbound.shop_id,
                    platform=inbound.platform,
                    external_msg_id=inbound.external_msg_id,
                    role="buyer",
                    content=inbound.content,
                    intent=intent,
                    risk_level=risk_level,
                    created_at=now,
                )
                ai_msg = Message(
                    conv_id=conv.conv_id,
                    shop_id=inbound.shop_id,
                    platform=inbound.platform,
                    external_msg_id=None,
                    role="ai",
                    content=reply_text,
                    intent=intent,
                    risk_level=risk_level,
                    decision=decision,
                    top_retrieval_score=top_score,
                    confidence=round(confidence, 4),
                    cited_chunk_ids=cited_chunk_ids,
                    handoff_reason=handoff_reason,
                    latency_ms=latency_ms,
                    trace_id=trace_id,
                    created_at=now,
                )
                session.add_all([buyer_msg, ai_msg])

                if create_ticket:
                    ticket_id = f"tkt_{uuid.uuid4().hex[:16]}"
                    recent_snippet = " | ".join(
                        f"{t.get('role')}:{str(t.get('content', ''))[:40]}" for t in history[-4:]
                    )
                    summary = (
                        f"原因={handoff_reason or decision}; 意图={intent}; "
                        f"最高检索分={top_score:.3f}"
                        + (f"; 前文={recent_snippet}" if recent_snippet else "")
                    )
                    ticket = HandoffTicket(
                        ticket_id=ticket_id,
                        conv_id=conv.conv_id,
                        shop_id=inbound.shop_id,
                        buyer_question=inbound.content,
                        trigger_reason=(handoff_reason or "low_confidence")[:32],
                        context_summary=summary,
                        status="open",
                        kb_promoted=False,
                        created_at=now,
                    )
                    session.add(ticket)

                await session.commit()
        except IntegrityError:
            # Concurrent duplicate hit PG UNIQUE(platform, external_msg_id)
            existing = await self._find_duplicate_response(inbound)
            if existing is not None:
                return existing
            raise

        await self._save_session_history(
            inbound.shop_id, inbound.buyer_id, history, inbound.content, reply_text
        )

        return CSChatResponse(
            conv_id=conv.conv_id,
            shop_id=inbound.shop_id,
            buyer_id=inbound.buyer_id,
            platform=inbound.platform,
            reply_text=reply_text,
            intent=intent,
            risk_level=risk_level,
            decision=decision,  # type: ignore[arg-type]
            top_retrieval_score=top_score,
            kb_top_score=round(kb_top_score, 4),
            qa_top_score=round(qa_top_score, 4),
            confidence=round(confidence, 4),
            cited_chunk_ids=cited_chunk_ids,
            handoff_ticket_id=ticket_id,
            handoff_reason=handoff_reason,
            latency_ms=latency_ms,
            trace_id=trace_id,
            duplicate=False,
        )
