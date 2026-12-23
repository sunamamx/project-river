"""Tests for Phase 5 ops automation endpoints, cosine clustering, and workflow templates."""

import asyncio
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.db.models import (
    Base,
    Conversation,
    DailyMetric,
    HandoffTicket,
    Message,
    Order,
    Product,
    Shop,
)
from app.main import create_app
from app.services.ops import OpsAutomationService, single_pass_cosine_cluster
from tests.conftest import make_mock_container


class _InMemoryPostgres:
    def __init__(self, factory: async_sessionmaker) -> None:
        self._factory = factory

    def session(self):
        return self._factory()

    async def close(self) -> None:
        return None


async def _setup_phase5_db():
    sql_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with sql_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(sql_engine, expire_on_commit=False)

    now = datetime.now(UTC)
    async with factory() as s:
        s.add(
            Shop(
                shop_id="ks_apparel_01",
                name="极简重磅男装",
                platform="kuaishou",
                category="男装",
            )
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
                    stock=12,
                    sales_7d=130,
                    return_rate_30d=Decimal("0.0800"),
                    selling_points="重磅纯棉不起球",
                ),
                Product(
                    product_id="KS-A-002",
                    shop_id="ks_apparel_01",
                    sku_code="SKU-A2",
                    title="高退货测试外套",
                    category="外套",
                    price=Decimal("199.00"),
                    cost=Decimal("90.00"),
                    stock=200,
                    sales_7d=5,
                    return_rate_30d=Decimal("0.2600"),
                    selling_points="修身版型",
                ),
            ]
        )
        s.add(
            Order(
                order_id="KS202612239001",
                shop_id="ks_apparel_01",
                buyer_id="b1",
                product_id="KS-A-001",
                sku_spec="黑色/XL",
                quantity=1,
                pay_amount=Decimal("129.00"),
                order_status="shipped",
                carrier="中通快递",
                tracking_no="ZT999",
                logistics_json=[],
                after_sales_status="none",
                created_at=now,
            )
        )
        s.add(
            Conversation(
                conv_id="conv_p5_1",
                shop_id="ks_apparel_01",
                platform="kuaishou",
                buyer_id="b1",
                status="ai_active",
                created_at=now,
                last_message_at=now,
            )
        )
        s.add_all(
            [
                Message(
                    conv_id="conv_p5_1",
                    shop_id="ks_apparel_01",
                    platform="kuaishou",
                    role="buyer",
                    content="这件卫衣洗了会缩水吗？",
                    created_at=now,
                ),
                Message(
                    conv_id="conv_p5_1",
                    shop_id="ks_apparel_01",
                    platform="kuaishou",
                    role="ai",
                    content="经过预缩水工艺处理，冷水机洗不易缩水。",
                    decision="auto_replied",
                    latency_ms=650,
                    created_at=now,
                ),
            ]
        )
        s.add_all(
            [
                HandoffTicket(
                    ticket_id="tkt_res_1",
                    conv_id="conv_p5_1",
                    shop_id="ks_apparel_01",
                    buyer_question="卫衣洗完会不会缩水变形？",
                    trigger_reason="low_retrieval_score",
                    status="resolved",
                    human_reply="本款采用预缩水工艺，冷水轻柔洗基本不缩水，请勿高温烘干。",
                    kb_promoted=False,
                    created_at=now,
                    resolved_at=now,
                ),
                HandoffTicket(
                    ticket_id="tkt_res_2",
                    conv_id="conv_p5_1",
                    shop_id="ks_apparel_01",
                    buyer_question="什么时候发顺丰？",
                    trigger_reason="low_retrieval_score",
                    status="resolved",
                    human_reply="默认发中通快递，如需顺丰可拍运费补差链接。",
                    kb_promoted=False,
                    created_at=now,
                    resolved_at=now,
                ),
                HandoffTicket(
                    ticket_id="tkt_res_empty",
                    conv_id="conv_p5_1",
                    shop_id="ks_apparel_01",
                    buyer_question="空回复工单",
                    trigger_reason="low_retrieval_score",
                    status="resolved",
                    human_reply="   ",
                    kb_promoted=False,
                    created_at=now,
                    resolved_at=now,
                ),
                HandoffTicket(
                    ticket_id="tkt_open_1",
                    conv_id="conv_p5_1",
                    shop_id="ks_apparel_01",
                    buyer_question="我要改价",
                    trigger_reason="high_risk_rule",
                    status="open",
                    kb_promoted=False,
                    created_at=now,
                ),
            ]
        )
        await s.commit()

    return sql_engine, factory


def test_single_pass_cosine_cluster_threshold_behavior() -> None:
    texts = [
        "卫衣洗了会缩水吗",
        "卫衣机洗会不会缩水变形",
        "什么时候发顺丰快递",
        "能发顺丰吗多久到",
        "有发票吗",
    ]
    vectors = [
        [1.0, 0.0, 0.0],
        [0.98, 0.20, 0.0],  # cosine ~ 0.98 with cluster 1 -> merged
        [0.0, 1.0, 0.0],
        [0.10, 0.99, 0.0],  # cosine ~ 0.99 with cluster 2 -> merged
        [0.0, 0.0, 1.0],
    ]
    clusters = single_pass_cosine_cluster(texts, vectors, threshold=0.80, top_n=5)
    assert len(clusters) == 3
    assert clusters[0]["count"] == 2
    assert clusters[1]["count"] == 2
    assert clusters[2]["count"] == 1


@pytest.mark.asyncio
async def test_daily_digest_clustering_llm_and_idempotent_upsert() -> None:
    sql_engine, factory = await _setup_phase5_db()
    settings = Settings(_env_file=None, llm_api_key="")
    container = make_mock_container(settings=settings)
    container.postgres = _InMemoryPostgres(factory)  # type: ignore[assignment]

    # Map shrink-related texts to same direction, others orthogonal
    async def _fake_embed_texts(texts: list[str]) -> list[list[float]]:
        vecs: list[list[float]] = []
        for t in texts:
            if "缩水" in t:
                vecs.append([1.0, 0.0, 0.0])
            elif "顺丰" in t:
                vecs.append([0.0, 1.0, 0.0])
            else:
                vecs.append([0.0, 0.0, 1.0])
        return vecs

    container.embedding.embed_texts = AsyncMock(side_effect=_fake_embed_texts)

    try:
        svc = OpsAutomationService(container)
        d1 = await svc.generate_daily_digest(metric_date=date(2026, 12, 23), days=1)
        assert d1.metric_date == "2026-12-23"
        assert d1.order_count == 1
        assert d1.gmv == 129.0
        assert d1.llm_summarized is False
        assert len(d1.pain_points) >= 2
        assert d1.pain_points[0].count == 2  # two shrink-related questions clustered together
        assert "电商经营与智能客服日报" in d1.markdown

        # Second call with LLM enabled updates the same DailyMetric row idempotently
        container.settings = Settings(_env_file=None, llm_api_key="sk-test")
        llm_json = json.dumps(
            {
                "items": [
                    {
                        "cluster_id": 1,
                        "title": "纯棉卫衣洗涤缩水顾虑",
                        "suggestion": "在详情页首屏补充预缩水工艺与洗涤说明。",
                    }
                ]
            },
            ensure_ascii=False,
        )
        container.llm.chat_completion = AsyncMock(
            return_value=SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=llm_json))]
            )
        )
        d2 = await svc.generate_daily_digest(metric_date=date(2026, 12, 23), days=1)
        assert d2.llm_summarized is True
        assert d2.pain_points[0].title == "纯棉卫衣洗涤缩水顾虑"

        async with factory() as s:
            rows = list((await s.execute(select(DailyMetric))).scalars().all())
            assert len(rows) == 1
    finally:
        await sql_engine.dispose()


@pytest.mark.asyncio
async def test_promote_resolved_qa_flywheel_and_dedup() -> None:
    sql_engine, factory = await _setup_phase5_db()
    container = make_mock_container()
    container.postgres = _InMemoryPostgres(factory)  # type: ignore[assignment]
    container.embedding.embed_one = AsyncMock(return_value=[0.1] * 8)
    container.milvus.upsert_qa_memory = AsyncMock(
        side_effect=[
            {"action": "inserted", "qa_id": "qa_tkt_res_1"},
            {"action": "dedup_updated", "qa_id": "qa_existing_2"},
        ]
    )

    try:
        svc = OpsAutomationService(container)
        res = await svc.promote_resolved_qa(limit=50)
        assert res.scanned == 3
        assert res.inserted == 1
        assert res.dedup_updated == 1
        assert res.skipped == 1
        assert res.failed == 0

        # Promoted tickets are marked kb_promoted=True and skipped on subsequent runs
        res_again = await svc.promote_resolved_qa(limit=50)
        assert res_again.scanned == 1  # only the empty-reply ticket remains unpromoted
        assert res_again.skipped == 1
        assert res_again.inserted == 0
    finally:
        await sql_engine.dispose()


def test_ops_api_endpoints_and_workflow_files_valid() -> None:
    sql_engine, factory = asyncio.run(_setup_phase5_db())
    settings = Settings(_env_file=None, llm_api_key="")
    container = make_mock_container(settings=settings)
    container.postgres = _InMemoryPostgres(factory)  # type: ignore[assignment]
    container.embedding.embed_texts = AsyncMock(return_value=[[1.0, 0.0]] * 5)
    app = create_app(settings=settings, container=container)

    try:
        with TestClient(app) as client:
            r_alerts = client.get("/api/v1/ops/alerts")
            assert r_alerts.status_code == 200
            alerts_body = r_alerts.json()
            assert alerts_body["has_alerts"] is True
            assert alerts_body["open_tickets"] == 1
            assert alerts_body["summary"]["stockout_risk_count"] == 1
            assert alerts_body["summary"]["high_return_count"] == 1

            r_digest = client.post("/api/v1/ops/daily-digest", json={"days": 7})
            assert r_digest.status_code == 200
            assert "电商经营与智能客服日报" in r_digest.json()["markdown"]
    finally:
        asyncio.run(sql_engine.dispose())

    # Validate workflow JSON/YAML & systemd deployment files
    root = Path(__file__).resolve().parent.parent
    n8n_files = sorted((root / "workflows").glob("n8n_*.json"))
    assert len(n8n_files) == 4
    for f in n8n_files:
        data = json.loads(f.read_text(encoding="utf-8"))
        assert isinstance(data.get("nodes"), list) and len(data["nodes"]) >= 3
        assert isinstance(data.get("connections"), dict)

    dify_yaml = (root / "workflows" / "dify_kb_tool_openapi.yaml").read_text(encoding="utf-8")
    assert "openapi: 3.1.0" in dify_yaml
    assert "/api/v1/kb/search:" in dify_yaml

    service_unit = (root / "deploy" / "ecom-copilot.service").read_text(encoding="utf-8")
    assert "--workers 1" in service_unit
    assert "--port 8100" in service_unit
    assert (root / "deploy" / "pg-backup-ecom.timer").is_file()
    assert (root / "deploy" / "pg-backup-ecom.service").is_file()
