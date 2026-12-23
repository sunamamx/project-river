"""Offline unit tests for Smart CS 4-layer anti-hallucination engine."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.adapters.base import InboundMessage
from app.core.config import Settings
from app.db.models import Base, HandoffTicket, Message, Order, Product, Shop
from app.services.cs.engine import RateLimitExceededError, ShopNotFoundError, SmartCSEngine
from app.services.cs.rules import evaluate_gate1, extract_order_id, is_specific_order_query
from tests.conftest import make_mock_container


class _InMemoryPostgres:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = session_factory

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self._factory() as s:
            yield s


async def _setup_engine_fixture(
    *,
    kb_hits: list[dict] | None = None,
    qa_hits: list[dict] | None = None,
    llm_json: dict | None = None,
    llm_side_effect: Exception | None = None,
    rate_count: int = 1,
):
    sql_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with sql_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(sql_engine, expire_on_commit=False)

    async with factory() as s:
        s.add(
            Shop(
                shop_id="ks_apparel_01",
                name="星辰潮流男装旗舰店",
                platform="kuaishou",
                category="apparel",
            )
        )
        s.add(
            Product(
                product_id="KS-M-001",
                shop_id="ks_apparel_01",
                sku_code="XCM-HD-380",
                title="重磅380g纯棉连帽卫衣",
                category="卫衣",
                price=Decimal("129.00"),
                cost=Decimal("54.00"),
                stock=22,
                sales_7d=340,
                return_rate_30d=Decimal("0.1120"),
                specs_json={"fabric": "100%纯棉"},
                selling_points="380g重磅纯棉",
            )
        )
        s.add(
            Order(
                order_id="KS202612230001",
                shop_id="ks_apparel_01",
                buyer_id="buyer_ok",
                product_id="KS-M-001",
                sku_spec="炭黑色 / L码",
                quantity=1,
                pay_amount=Decimal("129.00"),
                order_status="shipped",
                carrier="中通快递",
                tracking_no="ZTO123456",
                after_sales_status="none",
                logistics_json=[{"time": "2026-12-23 08:15", "desc": "派送中"}],
            )
        )
        s.add(
            Order(
                order_id="KS202612230099",
                shop_id="ks_apparel_01",
                buyer_id="buyer_dispute",
                product_id="KS-M-001",
                sku_spec="炭黑色 / M码",
                quantity=1,
                pay_amount=Decimal("129.00"),
                order_status="refunding",
                carrier="中通快递",
                tracking_no="ZTO999999",
                after_sales_status="dispute",
                logistics_json=[],
            )
        )
        await s.commit()

    settings = Settings(
        _env_file=None,
        cs_kb_threshold=0.58,
        cs_qa_memory_threshold=0.78,
        cs_confidence_threshold=0.75,
        cs_rate_limit_per_min=20,
    )
    container = make_mock_container(settings=settings)
    container.postgres = _InMemoryPostgres(factory)  # type: ignore[assignment]
    container.redis.incr_with_ttl = AsyncMock(return_value=rate_count)
    container.redis.set_if_absent = AsyncMock(return_value=True)
    container.redis.get_value = AsyncMock(return_value=None)
    container.redis.set_value = AsyncMock(return_value=None)
    container.langfuse.record_trace = MagicMock(return_value="trace_test_001")

    if llm_side_effect is not None:
        container.llm.chat_json = AsyncMock(side_effect=llm_side_effect)
    else:
        container.llm.chat_json = AsyncMock(
            return_value=llm_json
            or {
                "intent": "size_fit",
                "answer": "175cm、150斤建议选XL码，宽松落肩版型。",
                "confidence": 0.92,
                "need_handoff": False,
                "handoff_reason": None,
                "cited_chunk_ids": ["doc_1#v1#c000"],
            }
        )

    kb_sync = AsyncMock()
    kb_sync.search = AsyncMock(
        return_value={
            "kb_hits": kb_hits if kb_hits is not None else [],
            "qa_hits": qa_hits if qa_hits is not None else [],
            "latency_ms": 5.0,
        }
    )

    engine = SmartCSEngine(container, kb_sync=kb_sync)
    return engine, container, factory, sql_engine, kb_sync


def test_gate1_rules_never_false_positive_on_kefu() -> None:
    # Standalone "客服" must PASS Gate 1
    assert evaluate_gate1("客服在吗，175体重150斤穿什么码？").action == "pass"
    # Explicit human phrases must trigger handoff
    res = evaluate_gate1("我要转人工客服处理")
    assert res.action == "handoff"
    assert res.trigger_reason == "user_requested"
    # High risk complaints / bargaining / address change must trigger handoff
    assert evaluate_gate1("我要去315投诉你们").trigger_reason == "high_risk_rule"
    assert evaluate_gate1("帮我改价便宜点吧").trigger_reason == "high_risk_rule"
    assert evaluate_gate1("刚下单帮我修改地址").trigger_reason == "high_risk_rule"
    # Pure greeting
    assert evaluate_gate1("你好呀！").action == "greeting"
    # Order extraction & policy distinction
    assert extract_order_id("查一下 KS202612230001 物流") == "KS202612230001"
    assert is_specific_order_query("你们发什么快递？新疆包邮吗？") is False
    assert is_specific_order_query("我的订单发货了吗？") is True


@pytest.mark.asyncio
async def test_gate1_handoff_and_greeting_zero_llm() -> None:
    engine, container, factory, sql_engine, kb_sync = await _setup_engine_fixture()
    try:
        # Pure greeting -> auto_replied, 0 LLM, 0 Milvus
        g_resp = await engine.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="b_greet",
                content="你好",
            )
        )
        assert g_resp.decision == "auto_replied"
        assert container.llm.chat_json.await_count == 0
        assert kb_sync.search.await_count == 0

        # High-risk complaint -> handoff + ticket created, 0 LLM
        h_resp = await engine.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="b_comp",
                content="衣服破损了我要差评投诉！",
            )
        )
        assert h_resp.decision == "handoff"
        assert h_resp.handoff_reason == "high_risk_rule"
        assert h_resp.handoff_ticket_id is not None
        assert container.llm.chat_json.await_count == 0

        async with factory() as s:
            tickets = list((await s.execute(select(HandoffTicket))).scalars().all())
            assert len(tickets) == 1
            assert tickets[0].trigger_reason == "high_risk_rule"
    finally:
        await sql_engine.dispose()


@pytest.mark.asyncio
async def test_gate2_missing_order_clarify_and_dispute_handoff() -> None:
    engine, container, _, sql_engine, _ = await _setup_engine_fixture()
    try:
        # Missing order -> clarify, 0 LLM
        clarify_resp = await engine.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="buyer_nobody",
                content="帮我查一下我的订单物流到哪了",
            )
        )
        assert clarify_resp.decision == "clarify"
        assert clarify_resp.handoff_ticket_id is None
        assert container.llm.chat_json.await_count == 0

        # Dispute order -> immediate handoff + ticket
        dispute_resp = await engine.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="buyer_dispute",
                content="查一下订单 KS202612230099 的退货进度",
            )
        )
        assert dispute_resp.decision == "handoff"
        assert dispute_resp.handoff_ticket_id is not None
        assert container.llm.chat_json.await_count == 0
    finally:
        await sql_engine.dispose()


@pytest.mark.asyncio
async def test_gate3_strict_refusal_on_low_retrieval_score() -> None:
    engine, container, _, sql_engine, _ = await _setup_engine_fixture(
        kb_hits=[{"chunk_id": "doc_x#v1#c000", "score": 0.31, "title": "t", "content": "c"}],
        qa_hits=[{"qa_id": "qa_1", "score": 0.42, "question": "q", "answer": "a"}],
    )
    try:
        resp = await engine.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="b_trap",
                content="请问你们老板私人手机号是多少？",
            )
        )
        assert resp.decision == "rejected_handoff"
        assert resp.handoff_reason == "low_retrieval_score"
        assert resp.handoff_ticket_id is not None
        assert container.llm.chat_json.await_count == 0
    finally:
        await sql_engine.dispose()


@pytest.mark.asyncio
async def test_gate4_success_and_post_validation_downgrades() -> None:
    good_kb = [
        {
            "chunk_id": "doc_1#v1#c000",
            "doc_type": "product",
            "score": 0.84,
            "title": "重磅卫衣尺码表",
            "content": "XL建议175-183cm 145-165斤",
        }
    ]
    # 1. Valid cited answer -> auto_replied
    engine, _, _, sql_engine, _ = await _setup_engine_fixture(kb_hits=good_kb)
    try:
        ok_resp = await engine.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="b_ok",
                content="客服在吗，175cm 150斤穿什么码？",
            )
        )
        assert ok_resp.decision == "auto_replied"
        assert ok_resp.cited_chunk_ids == ["doc_1#v1#c000"]
        assert ok_resp.handoff_ticket_id is None
    finally:
        await sql_engine.dispose()

    # 2. Forbidden promise in LLM output -> forced handoff
    engine2, _, _, sql_engine2, _ = await _setup_engine_fixture(
        kb_hits=good_kb,
        llm_json={
            "intent": "size_fit",
            "answer": "放心拍XL，一定能穿而且保证不掉色！",
            "confidence": 0.95,
            "need_handoff": False,
            "handoff_reason": None,
            "cited_chunk_ids": ["doc_1#v1#c000"],
        },
    )
    try:
        bad_resp = await engine2.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="b_forbid",
                content="175cm穿XL合适吗？会掉色吗？",
            )
        )
        assert bad_resp.decision == "handoff"
        assert bad_resp.handoff_reason == "forbidden_promise"
        assert bad_resp.handoff_ticket_id is not None
    finally:
        await sql_engine2.dispose()

    # 3. Missing / fabricated citations on pure KB query -> forced rejected_handoff
    engine3, _, _, sql_engine3, _ = await _setup_engine_fixture(
        kb_hits=good_kb,
        llm_json={
            "intent": "size_fit",
            "answer": "建议拍XL码。",
            "confidence": 0.90,
            "need_handoff": False,
            "handoff_reason": None,
            "cited_chunk_ids": ["fake_chunk_id"],
        },
    )
    try:
        nocite_resp = await engine3.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="b_nocite",
                content="175cm穿什么码？",
            )
        )
        assert nocite_resp.decision == "rejected_handoff"
        assert nocite_resp.handoff_reason == "low_confidence"
    finally:
        await sql_engine3.dispose()

    # 4. LLM runtime failure -> safe handoff degradation
    engine4, _, _, sql_engine4, _ = await _setup_engine_fixture(
        kb_hits=good_kb,
        llm_side_effect=RuntimeError("LLM timeout"),
    )
    try:
        err_resp = await engine4.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="b_err",
                content="卫衣是什么面料？",
            )
        )
        assert err_resp.decision == "handoff"
        assert err_resp.handoff_reason == "llm_error"
    finally:
        await sql_engine4.dispose()


@pytest.mark.asyncio
async def test_idempotency_rate_limit_and_unknown_shop() -> None:
    good_kb = [{"chunk_id": "doc_1#v1#c000", "score": 0.85, "title": "t", "content": "c"}]
    engine, container, factory, sql_engine, _ = await _setup_engine_fixture(kb_hits=good_kb)
    try:
        # Unknown shop -> ShopNotFoundError
        with pytest.raises(ShopNotFoundError):
            await engine.handle_message(
                InboundMessage(
                    platform="kuaishou",
                    shop_id="no_such_shop",
                    buyer_id="b1",
                    content="你好",
                )
            )

        # First message succeeds; second with same external_msg_id returns duplicate=True
        msg = InboundMessage(
            platform="kuaishou",
            shop_id="ks_apparel_01",
            buyer_id="b_dup",
            external_msg_id="ext_dup_001",
            content="175穿什么码？",
        )
        first = await engine.handle_message(msg)
        assert first.duplicate is False
        assert container.llm.chat_json.await_count == 1

        container.redis.set_if_absent = AsyncMock(return_value=False)
        second = await engine.handle_message(msg)
        assert second.duplicate is True
        assert second.reply_text == first.reply_text
        assert container.llm.chat_json.await_count == 1

        async with factory() as s:
            msgs = list((await s.execute(select(Message))).scalars().all())
            assert len(msgs) == 2  # only 1 buyer + 1 ai

        # Rate limit exceeded
        container.redis.incr_with_ttl = AsyncMock(return_value=21)
        with pytest.raises(RateLimitExceededError):
            await engine.handle_message(
                InboundMessage(
                    platform="kuaishou",
                    shop_id="ks_apparel_01",
                    buyer_id="b_spam",
                    content="你好",
                )
            )
    finally:
        await sql_engine.dispose()


@pytest.mark.asyncio
async def test_idor_order_isolation_and_non_order_dispute_not_blocked() -> None:
    good_kb = [
        {
            "chunk_id": "doc_1#v1#c000",
            "doc_type": "product",
            "score": 0.85,
            "title": "重磅卫衣尺码表",
            "content": "XL建议175-183cm 145-165斤",
        }
    ]
    engine, container, factory, sql_engine, _ = await _setup_engine_fixture(kb_hits=good_kb)
    try:
        async with factory() as s:
            s.add(
                Order(
                    order_id="KS202612230088",
                    shop_id="ks_apparel_01",
                    buyer_id="buyer_owner",
                    product_id="KS-A-001",
                    sku_spec="黑色/XL",
                    quantity=1,
                    pay_amount=Decimal("129.00"),
                    order_status="shipped",
                    carrier="中通快递",
                    tracking_no="ZT888888",
                    logistics_json=[],
                    after_sales_status="dispute",
                )
            )
            await s.commit()

        # 1. Another buyer querying buyer_owner's order_id must NOT see it (IDOR blocked -> clarify)
        idor_resp = await engine.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="buyer_attacker",
                content="帮我查一下订单 KS202612230088 的物流",
            )
        )
        assert idor_resp.decision == "clarify"
        assert idor_resp.handoff_reason == "missing_order"
        assert "KS/DY" in idor_resp.reply_text

        # 2. buyer_owner asking a non-order question should NOT be blocked by past dispute
        size_resp = await engine.handle_message(
            InboundMessage(
                platform="kuaishou",
                shop_id="ks_apparel_01",
                buyer_id="buyer_owner",
                content="175cm 150斤穿什么码？",
            )
        )
        assert size_resp.decision == "auto_replied"
        assert container.llm.chat_json.await_count == 1
    finally:
        await sql_engine.dispose()
