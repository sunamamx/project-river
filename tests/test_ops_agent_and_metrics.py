"""Unit and API tests for Phase 4 Ops Agent Hub, 6 tools, Metrics Overview, and Web UI."""

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.db.models import Base, Conversation, HandoffTicket, Message, Order, Product, Shop
from app.main import create_app
from app.services.agent import AgentChatRequest, OpsAgentOrchestrator, OpsAgentToolkit
from tests.conftest import make_mock_container


class _InMemoryPostgres:
    def __init__(self, factory: async_sessionmaker) -> None:
        self._factory = factory

    def session(self):
        return self._factory()

    async def close(self) -> None:
        return None


async def _setup_ops_db():
    sql_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with sql_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(sql_engine, expire_on_commit=False)

    now = datetime.now(UTC)
    async with factory() as s:
        s.add_all(
            [
                Shop(
                    shop_id="ks_apparel_01",
                    name="极简重磅男装",
                    platform="kuaishou",
                    category="男装",
                ),
                Shop(
                    shop_id="dy_apparel_04",
                    name="户外冲锋衣专营",
                    platform="douyin",
                    category="户外",
                ),
            ]
        )
        s.add_all(
            [
                Product(
                    product_id="KS-A-001",
                    shop_id="ks_apparel_01",
                    sku_code="SKU-A1",
                    title="420g重磅纯棉连帽卫衣",
                    category="卫衣",
                    price=Decimal("129.00"),
                    cost=Decimal("52.00"),
                    stock=18,  # low stock + high sales -> stockout_risk
                    sales_7d=140,
                    return_rate_30d=Decimal("0.0800"),
                    selling_points="重磅纯棉不起球",
                ),
                Product(
                    product_id="KS-A-002",
                    shop_id="ks_apparel_01",
                    sku_code="SKU-A2",
                    title="基础款纯棉长袖T恤",
                    category="T恤",
                    price=Decimal("59.00"),
                    cost=Decimal("25.00"),
                    stock=220,  # high stock + low sales -> slow_moving
                    sales_7d=4,
                    return_rate_30d=Decimal("0.0500"),
                    selling_points="百搭打底",
                ),
                Product(
                    product_id="DY-O-001",
                    shop_id="dy_apparel_04",
                    sku_code="SKU-O1",
                    title="三合一防风防水冲锋衣",
                    category="外套",
                    price=Decimal("269.00"),
                    cost=Decimal("115.00"),
                    stock=85,
                    sales_7d=95,
                    return_rate_30d=Decimal("0.2400"),  # high_return
                    selling_points="防风防水抓绒内胆",
                ),
            ]
        )
        s.add(
            Order(
                order_id="KS202612230001",
                shop_id="ks_apparel_01",
                buyer_id="buyer_01",
                product_id="KS-A-001",
                sku_spec="黑色/XL",
                quantity=1,
                pay_amount=Decimal("129.00"),
                order_status="shipped",
                carrier="中通快递",
                tracking_no="ZT123456",
                logistics_json=[{"time": "2026-12-23 10:00", "status": "已到达杭州转运中心"}],
                after_sales_status="none",
            )
        )
        s.add_all(
            [
                Conversation(
                    conv_id="conv_1",
                    shop_id="ks_apparel_01",
                    platform="kuaishou",
                    buyer_id="b1",
                    status="ai_active",
                    created_at=now,
                    last_message_at=now,
                ),
                Conversation(
                    conv_id="conv_2",
                    shop_id="dy_apparel_04",
                    platform="douyin",
                    buyer_id="b2",
                    status="handed_off",
                    first_handoff_at=now,
                    created_at=now,
                    last_message_at=now,
                ),
            ]
        )
        s.add_all(
            [
                Message(
                    conv_id="conv_1",
                    shop_id="ks_apparel_01",
                    platform="kuaishou",
                    role="ai",
                    content="建议XL码",
                    decision="auto_replied",
                    latency_ms=820,
                    created_at=now,
                ),
                Message(
                    conv_id="conv_2",
                    shop_id="dy_apparel_04",
                    platform="douyin",
                    role="ai",
                    content="已转人工",
                    decision="rejected_handoff",
                    handoff_reason="low_retrieval_score",
                    latency_ms=450,
                    created_at=now,
                ),
            ]
        )
        s.add(
            HandoffTicket(
                ticket_id="tkt_open_1",
                conv_id="conv_2",
                shop_id="dy_apparel_04",
                buyer_question="你们能防子弹吗？",
                trigger_reason="low_retrieval_score",
                status="open",
                created_at=now,
            )
        )
        await s.commit()

    return sql_engine, factory


@pytest.mark.asyncio
async def test_all_six_ops_tools() -> None:
    sql_engine, factory = await _setup_ops_db()
    container = make_mock_container()
    container.postgres = _InMemoryPostgres(factory)  # type: ignore[assignment]

    mock_kb = SimpleNamespace(
        search=AsyncMock(
            return_value={
                "kb_hits": [
                    {
                        "chunk_id": "prod_DY-O-001#v1#c0",
                        "doc_id": "prod_DY-O-001",
                        "score": 0.88,
                        "metadata_json": json.dumps({"product_id": "DY-O-001"}),
                    }
                ]
            }
        )
    )
    toolkit = OpsAgentToolkit(container, kb_sync=mock_kb)  # type: ignore[arg-type]

    try:
        # 1. search_products_hybrid (Milvus hit + PG filter)
        res_search = await toolkit.search_products_hybrid(query="防风防水冲锋衣", max_price=300)
        assert res_search["retrieval_mode"] == "hybrid_milvus_pg"
        assert res_search["count"] == 1
        assert res_search["items"][0]["product_id"] == "DY-O-001"

        # 2. analyze_hot_products
        res_hot = await toolkit.analyze_hot_products(limit=5)
        assert res_hot["count"] == 3
        assert res_hot["items"][0]["product_id"] == "KS-A-001"
        assert res_hot["items"][0]["tier"] == "爆品"

        # 3. check_inventory_alerts
        res_alerts = await toolkit.check_inventory_alerts()
        assert res_alerts["summary"]["stockout_risk_count"] == 1
        assert res_alerts["stockout_risk"][0]["product_id"] == "KS-A-001"
        assert res_alerts["summary"]["slow_moving_count"] == 1
        assert res_alerts["slow_moving"][0]["product_id"] == "KS-A-002"
        assert res_alerts["summary"]["high_return_count"] == 1
        assert res_alerts["high_return"][0]["product_id"] == "DY-O-001"

        # 4. simulate_pricing_margin
        res_margin = await toolkit.simulate_pricing_margin(
            product_id="KS-A-001", target_price=119.0
        )
        assert res_margin["profitable"] is True
        assert res_margin["gross_profit_per_unit"] > 50
        assert res_margin["breakeven_price"] < 119.0

        # 5. query_order_logistics
        res_order = await toolkit.query_order_logistics(order_id="KS202612230001")
        assert res_order["count"] == 1
        assert res_order["items"][0]["carrier"] == "中通快递"

        # 6. get_cs_quality_summary
        res_cs = await toolkit.get_cs_quality_summary(days=7)
        assert res_cs["total_inquiries"] == 2
        assert res_cs["ai_auto_reply_rate"] == 0.5
        assert res_cs["ai_closure_rate"] == 0.5
        assert res_cs["open_tickets"] == 1

        # 7. execute() tolerates extra unknown args and None optional args
        res_clean = await toolkit.execute(
            "analyze_hot_products",
            {"limit": None, "shop_id": None, "unexpected_llm_field": "ignored"},
        )
        assert res_clean["count"] == 3

        # 8. _extract_product_id falls back to doc_id when metadata_json is malformed
        assert (
            toolkit._extract_product_id(
                {"doc_id": "prod_KS-A-001", "metadata_json": "{bad_json"}
            )
            == "KS-A-001"
        )
    finally:
        await sql_engine.dispose()


@pytest.mark.asyncio
async def test_ops_agent_tool_calling_loop_and_degraded_mode() -> None:
    sql_engine, factory = await _setup_ops_db()
    settings = Settings(_env_file=None, llm_api_key="sk-test-key")
    container = make_mock_container(settings=settings)
    container.postgres = _InMemoryPostgres(factory)  # type: ignore[assignment]
    container.langfuse.record_trace = MagicMock(return_value="trace_ops_001")

    # Step 1: LLM calls check_inventory_alerts; Step 2: LLM returns final summary
    tc = SimpleNamespace(
        id="call_1",
        function=SimpleNamespace(
            name="check_inventory_alerts",
            arguments=json.dumps({"low_stock_threshold": 30}),
        ),
    )
    resp_step1 = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tc]))]
    )
    resp_step2 = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content="巡检完成：KS-A-001 存在断货风险，建议立即补货。",
                    tool_calls=[],
                )
            )
        ]
    )
    container.llm.chat_completion = AsyncMock(side_effect=[resp_step1, resp_step2])

    try:
        agent = OpsAgentOrchestrator(container)
        result = await agent.chat(AgentChatRequest(message="帮我巡检一下库存预警"))
        assert result.degraded is False
        assert result.steps_used == 1
        assert len(result.tool_traces) == 1
        assert result.tool_traces[0].tool_name == "check_inventory_alerts"
        assert "KS-A-001" in result.answer

        # Degraded mode when LLM_API_KEY is empty
        container_off = make_mock_container(settings=Settings(_env_file=None, llm_api_key=""))
        container_off.postgres = _InMemoryPostgres(factory)  # type: ignore[assignment]
        agent_off = OpsAgentOrchestrator(container_off)
        deg = await agent_off.chat(AgentChatRequest(message="测算 KS-A-001 降价到 119 元毛利"))
        assert deg.degraded is True
        assert deg.tool_traces[0].tool_name == "simulate_pricing_margin"
        assert deg.tool_traces[0].ok is True

        # Degraded mode with missing product_id/price explicitly notes example fallback
        deg_default = await agent_off.chat(AgentChatRequest(message="帮我算一下毛利"))
        assert deg_default.degraded is True
        assert "示例" in deg_default.answer
    finally:
        await sql_engine.dispose()


def test_agent_metrics_and_demo_ui_endpoints() -> None:
    sql_engine, factory = asyncio.run(_setup_ops_db())
    settings = Settings(_env_file=None, llm_api_key="")
    container = make_mock_container(settings=settings)
    container.postgres = _InMemoryPostgres(factory)  # type: ignore[assignment]
    container.langfuse.record_trace = MagicMock(return_value="trace_ops_001")
    app = create_app(settings=settings, container=container)

    try:
        with TestClient(app) as client:
            # 1. Demo UI root returns HTML
            r_ui = client.get("/")
            assert r_ui.status_code == 200
            assert "Ecom-Copilot" in r_ui.text

            # 2. Metrics overview endpoint
            r_metrics = client.get("/api/v1/metrics/overview?days=7")
            assert r_metrics.status_code == 200
            data = r_metrics.json()
            assert data["total_inquiries"] == 2
            assert len(data["shops"]) == 2

            # 3. Ops Agent chat endpoint (degraded direct-tool mode)
            r_agent = client.post(
                "/api/v1/agent/chat",
                json={"message": "分析本周爆品排行"},
            )
            assert r_agent.status_code == 200
            adata = r_agent.json()
            assert adata["degraded"] is True
            assert adata["tool_traces"][0]["tool_name"] == "analyze_hot_products"
    finally:
        asyncio.run(sql_engine.dispose())
