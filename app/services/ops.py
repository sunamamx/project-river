"""Operational automation services: daily digest with cosine clustering, QA flywheel, alerts."""

import json
import logging
import math
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.container import AppContainer
from app.core.llm import extract_json_object
from app.db.models import DailyMetric, HandoffTicket, Message, Order
from app.services.agent.tools import OpsAgentToolkit
from app.services.metrics import MetricsService

logger = logging.getLogger(__name__)


class PainPointCluster(BaseModel):
    cluster_id: int
    title: str
    count: int
    samples: list[str] = Field(default_factory=list)
    suggestion: str = ""


class DailyDigestResponse(BaseModel):
    metric_date: str
    shop_id: str
    days: int
    total_inquiries: int
    ai_auto_reply_rate: float
    ai_closure_rate: float
    avg_latency_ms: int
    p95_latency_ms: int
    handoff_count: int
    order_count: int
    gmv: float
    refund_count: int
    pain_points: list[PainPointCluster] = Field(default_factory=list)
    hot_products: list[dict[str, Any]] = Field(default_factory=list)
    alert_summary: dict[str, int] = Field(default_factory=dict)
    llm_summarized: bool = False
    markdown: str


class PromoteQAResponse(BaseModel):
    scanned: int
    inserted: int
    dedup_updated: int
    skipped: int
    failed: int
    items: list[dict[str, Any]] = Field(default_factory=list)


class OpsAlertsResponse(BaseModel):
    shop_id: str | None = None
    has_alerts: bool
    open_tickets: int
    summary: dict[str, int]
    stockout_risk: list[dict[str, Any]] = Field(default_factory=list)
    slow_moving: list[dict[str, Any]] = Field(default_factory=list)
    high_return: list[dict[str, Any]] = Field(default_factory=list)
    markdown: str


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors using pure Python."""
    if not vec_a or len(vec_a) != len(vec_b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a, b in zip(vec_a, vec_b, strict=True):
        dot += a * b
        norm_a += a * a
        norm_b += b * b
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


def single_pass_cosine_cluster(
    texts: list[str],
    vectors: list[list[float]],
    *,
    threshold: float = 0.80,
    top_n: int = 5,
) -> list[dict[str, Any]]:
    """Lightweight single-pass cosine clustering (>= threshold) with zero ML deps."""
    if not texts or len(texts) != len(vectors):
        return []

    clusters: list[dict[str, Any]] = []
    for raw_text, vec in zip(texts, vectors, strict=True):
        text = raw_text.strip()
        if not text:
            continue

        best_idx = -1
        best_sim = -1.0
        for idx, cluster in enumerate(clusters):
            sim = cosine_similarity(vec, cluster["centroid"])
            if sim > best_sim:
                best_sim = sim
                best_idx = idx

        if best_idx >= 0 and best_sim >= threshold:
            c = clusters[best_idx]
            n = c["count"]
            c["centroid"] = [
                (old * n + val) / (n + 1)
                for old, val in zip(c["centroid"], vec, strict=True)
            ]
            c["count"] = n + 1
            if text not in c["samples"] and len(c["samples"]) < 5:
                c["samples"].append(text)
        else:
            clusters.append(
                {
                    "centroid": list(vec),
                    "count": 1,
                    "representative": text,
                    "samples": [text],
                }
            )

    clusters.sort(key=lambda x: x["count"], reverse=True)
    results: list[dict[str, Any]] = []
    for idx, c in enumerate(clusters[:top_n], start=1):
        results.append(
            {
                "cluster_id": idx,
                "representative": c["representative"],
                "count": c["count"],
                "samples": c["samples"],
            }
        )
    return results


class OpsAutomationService:
    """Implements Phase 5 endpoints consumed by n8n scheduled workflows."""

    def __init__(
        self,
        container: AppContainer,
        metrics_service: MetricsService | None = None,
        toolkit: OpsAgentToolkit | None = None,
    ) -> None:
        self._container = container
        self._metrics = metrics_service or MetricsService(container)
        self._toolkit = toolkit or OpsAgentToolkit(container, metrics_service=self._metrics)

    async def generate_daily_digest(
        self,
        *,
        metric_date: date | None = None,
        days: int = 1,
        shop_id: str | None = None,
        cluster_threshold: float = 0.80,
    ) -> DailyDigestResponse:
        target_date = metric_date or datetime.now(UTC).date()
        since = datetime.now(UTC) - timedelta(days=max(1, days))

        overview = await self._metrics.get_overview(days=days, shop_id=shop_id)
        hot_res = await self._toolkit.analyze_hot_products(shop_id=shop_id, limit=3)
        alert_res = await self._toolkit.check_inventory_alerts(shop_id=shop_id)

        async with self._container.postgres.session() as session:
            order_stmt = select(Order).where(Order.created_at >= since)
            if shop_id:
                order_stmt = order_stmt.where(Order.shop_id == shop_id)
            orders = list((await session.execute(order_stmt)).scalars().all())

            # Collect handoff questions first (high value), then recent buyer messages
            tkt_stmt = select(HandoffTicket.buyer_question).where(
                HandoffTicket.created_at >= since
            )
            if shop_id:
                tkt_stmt = tkt_stmt.where(HandoffTicket.shop_id == shop_id)
            handoff_questions = list((await session.execute(tkt_stmt)).scalars().all())

            msg_stmt = (
                select(Message.content)
                .where(Message.role == "buyer", Message.created_at >= since)
                .limit(100)
            )
            if shop_id:
                msg_stmt = msg_stmt.where(Message.shop_id == shop_id)
            buyer_msgs = list((await session.execute(msg_stmt)).scalars().all())

        order_count = len(orders)
        gmv_dec = sum((o.pay_amount for o in orders), Decimal("0.00"))
        refund_count = sum(
            1
            for o in orders
            if o.order_status == "refunding"
            or o.after_sales_status in ("return_requested", "refunded", "dispute")
        )

        # Combine questions (cap at 120 to bound embedding batch size)
        candidate_questions = [
            q.strip() for q in (handoff_questions + buyer_msgs) if q and len(q.strip()) >= 4
        ][:120]

        raw_clusters = await self._cluster_questions(
            candidate_questions, threshold=cluster_threshold, top_n=5
        )
        pain_points, llm_summarized = await self._summarize_pain_points(raw_clusters)

        # Upsert DailyMetric snapshot in PostgreSQL
        scope_shop_id = shop_id or "ALL"
        async with self._container.postgres.session() as session:
            existing_stmt = select(DailyMetric).where(
                DailyMetric.metric_date == target_date,
                DailyMetric.shop_id == scope_shop_id,
            )
            existing = (await session.execute(existing_stmt)).scalar_one_or_none()
            pain_json = [p.model_dump() for p in pain_points]

            if existing is None:
                session.add(
                    DailyMetric(
                        metric_date=target_date,
                        shop_id=scope_shop_id,
                        total_inquiries=overview.total_inquiries,
                        ai_auto_replied=overview.ai_auto_replied,
                        ai_auto_reply_rate=overview.ai_auto_reply_rate,
                        total_convs=overview.total_convs,
                        ai_closed_convs=overview.ai_closed_convs,
                        ai_closure_rate=overview.ai_closure_rate,
                        avg_latency_ms=overview.avg_latency_ms,
                        p95_latency_ms=overview.p95_latency_ms,
                        handoff_count=overview.handoff_count,
                        order_count=order_count,
                        gmv=gmv_dec,
                        refund_count=refund_count,
                        top_pain_points_json=pain_json,
                    )
                )
            else:
                existing.total_inquiries = overview.total_inquiries
                existing.ai_auto_replied = overview.ai_auto_replied
                existing.ai_auto_reply_rate = overview.ai_auto_reply_rate
                existing.total_convs = overview.total_convs
                existing.ai_closed_convs = overview.ai_closed_convs
                existing.ai_closure_rate = overview.ai_closure_rate
                existing.avg_latency_ms = overview.avg_latency_ms
                existing.p95_latency_ms = overview.p95_latency_ms
                existing.handoff_count = overview.handoff_count
                existing.order_count = order_count
                existing.gmv = gmv_dec
                existing.refund_count = refund_count
                existing.top_pain_points_json = pain_json
            await session.commit()

        markdown = self._render_digest_markdown(
            metric_date=target_date.isoformat(),
            scope=scope_shop_id,
            overview=overview,
            order_count=order_count,
            gmv=float(gmv_dec),
            refund_count=refund_count,
            pain_points=pain_points,
            hot_products=hot_res.get("items", []),
            alert_summary=alert_res.get("summary", {}),
        )

        return DailyDigestResponse(
            metric_date=target_date.isoformat(),
            shop_id=scope_shop_id,
            days=days,
            total_inquiries=overview.total_inquiries,
            ai_auto_reply_rate=overview.ai_auto_reply_rate,
            ai_closure_rate=overview.ai_closure_rate,
            avg_latency_ms=overview.avg_latency_ms,
            p95_latency_ms=overview.p95_latency_ms,
            handoff_count=overview.handoff_count,
            order_count=order_count,
            gmv=float(gmv_dec),
            refund_count=refund_count,
            pain_points=pain_points,
            hot_products=hot_res.get("items", []),
            alert_summary=alert_res.get("summary", {}),
            llm_summarized=llm_summarized,
            markdown=markdown,
        )

    async def _cluster_questions(
        self,
        questions: list[str],
        *,
        threshold: float,
        top_n: int,
    ) -> list[dict[str, Any]]:
        if not questions:
            return []
        try:
            vectors = await self._container.embedding.embed_texts(questions)
            return single_pass_cosine_cluster(
                questions, vectors, threshold=threshold, top_n=top_n
            )
        except Exception as exc:
            logger.warning("Embedding clustering failed, falling back to frequency count: %s", exc)
            counts = Counter(questions).most_common(top_n)
            return [
                {
                    "cluster_id": idx,
                    "representative": q,
                    "count": cnt,
                    "samples": [q],
                }
                for idx, (q, cnt) in enumerate(counts, start=1)
            ]

    async def _summarize_pain_points(
        self, raw_clusters: list[dict[str, Any]]
    ) -> tuple[list[PainPointCluster], bool]:
        if not raw_clusters:
            return [], False

        fallback = [
            PainPointCluster(
                cluster_id=c["cluster_id"],
                title=c["representative"][:32],
                count=c["count"],
                samples=c["samples"],
                suggestion="建议将该高频问题补充至商品详情页 FAQ 与店铺知识库。",
            )
            for c in raw_clusters
        ]

        if not self._container.settings.llm_configured:
            return fallback, False

        prompt_payload = [
            {
                "cluster_id": c["cluster_id"],
                "count": c["count"],
                "samples": c["samples"],
            }
            for c in raw_clusters
        ]
        messages = [
            {
                "role": "system",
                "content": (
                    "你是电商运营数据分析师。请根据以下买家高频问题聚类，"
                    "为每个簇归纳简洁中文痛点标题（<=18字）和一条可落地的详情页/运营优化建议。"
                    '仅返回 JSON：{"items": [{"cluster_id": 1, "title": "...", '
                    '"suggestion": "..."}]}'
                ),
            },
            {
                "role": "user",
                "content": json.dumps(prompt_payload, ensure_ascii=False),
            },
        ]
        try:
            resp = await self._container.llm.chat_completion(
                messages=messages,
                temperature=0.2,
                max_tokens=600,
                response_format={"type": "json_object"},
            )
            parsed = extract_json_object(resp.choices[0].message.content or "")
            items_by_id = {
                int(item["cluster_id"]): item
                for item in (parsed.get("items") or [])
                if isinstance(item, dict) and "cluster_id" in item
            }
            enriched: list[PainPointCluster] = []
            for base in fallback:
                llm_item = items_by_id.get(base.cluster_id)
                if llm_item:
                    enriched.append(
                        PainPointCluster(
                            cluster_id=base.cluster_id,
                            title=str(llm_item.get("title") or base.title)[:40],
                            count=base.count,
                            samples=base.samples,
                            suggestion=str(llm_item.get("suggestion") or base.suggestion)[:200],
                        )
                    )
                else:
                    enriched.append(base)
            return enriched, True
        except Exception as exc:
            logger.warning("Pain-point LLM summary failed, using fallback: %s", exc)
            return fallback, False

    @staticmethod
    def _render_digest_markdown(
        *,
        metric_date: str,
        scope: str,
        overview: Any,
        order_count: int,
        gmv: float,
        refund_count: int,
        pain_points: list[PainPointCluster],
        hot_products: list[dict[str, Any]],
        alert_summary: dict[str, int],
    ) -> str:
        lines = [
            f"### 电商经营与智能客服日报（{metric_date} · 范围: {scope}）",
            "",
            "#### 1. 智能客服核心指标",
            (
                f"- 咨询总量：**{overview.total_inquiries}** | "
                f"转人工次数：**{overview.handoff_count}**"
            ),
            (
                f"- AI 自动回复率：**{overview.ai_auto_reply_rate * 100:.1f}%** | "
                f"纯 AI 独立闭环率：**{overview.ai_closure_rate * 100:.1f}%**"
            ),
            (
                f"- 首次响应耗时：均值 **{overview.avg_latency_ms}ms** / "
                f"P95 **{overview.p95_latency_ms}ms**"
            ),
            "",
            "#### 2. 订单与库存预警概览",
            (
                f"- 统计窗口订单：**{order_count}** 笔 | GMV：**¥{gmv:.2f}** | "
                f"退换/纠纷单：**{refund_count}** 笔"
            ),
            (
                f"- 断货风险：**{alert_summary.get('stockout_risk_count', 0)}** 款 | "
                f"滞销款：**{alert_summary.get('slow_moving_count', 0)}** 款 | "
                f"高退货率款：**{alert_summary.get('high_return_count', 0)}** 款"
            ),
            "",
            "#### 3. 爆品 Top 3",
        ]
        if hot_products:
            for item in hot_products:
                lines.append(
                    f"- `{item['product_id']}` {item['title']}（7日销量 {item['sales_7d']} / "
                    f"毛利率 {item['gross_margin_rate'] * 100:.1f}% / {item['tier']}）"
                )
        else:
            lines.append("- 暂无商品数据")

        lines.extend(["", "#### 4. 买家高频痛点聚类（Top 5）"])
        if pain_points:
            for p in pain_points:
                lines.append(f"- **{p.title}**（提及 {p.count} 次）：{p.suggestion}")
        else:
            lines.append("- 今日暂无新增高频痛点样本")

        return "\n".join(lines)

    async def promote_resolved_qa(
        self,
        *,
        shop_id: str | None = None,
        limit: int = 50,
        dedup_threshold: float = 0.92,
    ) -> PromoteQAResponse:
        """Promote resolved human handoff replies into Milvus ecom_qa_memory."""
        limit = max(1, min(int(limit), 200))
        async with self._container.postgres.session() as session:
            stmt = (
                select(HandoffTicket)
                .where(
                    HandoffTicket.status == "resolved",
                    HandoffTicket.kb_promoted.is_(False),
                )
                .order_by(HandoffTicket.resolved_at.asc())
                .limit(limit)
            )
            if shop_id:
                stmt = stmt.where(HandoffTicket.shop_id == shop_id)
            tickets = list((await session.execute(stmt)).scalars().all())

        inserted = 0
        dedup_updated = 0
        skipped = 0
        failed = 0
        items: list[dict[str, Any]] = []

        for t in tickets:
            answer = (t.human_reply or "").strip()
            question = (t.buyer_question or "").strip()
            if not answer or not question:
                skipped += 1
                items.append({"ticket_id": t.ticket_id, "status": "skipped", "reason": "empty"})
                continue

            try:
                vec = await self._container.embedding.embed_one(question)
                upsert_res = await self._container.milvus.upsert_qa_memory(
                    {
                        "qa_id": f"qa_{t.ticket_id}",
                        "shop_id": t.shop_id,
                        "intent": t.trigger_reason,
                        "question": question,
                        "answer": answer,
                        "source_ticket_id": t.ticket_id,
                        "embedding": vec,
                    },
                    dedup_threshold=dedup_threshold,
                )
                async with self._container.postgres.session() as session:
                    db_ticket = await session.get(HandoffTicket, t.ticket_id)
                    if db_ticket is not None:
                        db_ticket.kb_promoted = True
                        await session.commit()

                action = upsert_res.get("action", "inserted")
                if action == "dedup_updated":
                    dedup_updated += 1
                else:
                    inserted += 1
                items.append(
                    {
                        "ticket_id": t.ticket_id,
                        "qa_id": upsert_res.get("qa_id"),
                        "status": action,
                    }
                )
            except Exception as exc:
                failed += 1
                logger.warning("Failed to promote ticket %s to QA memory: %s", t.ticket_id, exc)
                items.append(
                    {
                        "ticket_id": t.ticket_id,
                        "status": "failed",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )

        return PromoteQAResponse(
            scanned=len(tickets),
            inserted=inserted,
            dedup_updated=dedup_updated,
            skipped=skipped,
            failed=failed,
            items=items,
        )

    async def get_operational_alerts(
        self,
        *,
        shop_id: str | None = None,
        low_stock_threshold: int = 30,
        high_return_threshold: float = 0.20,
    ) -> OpsAlertsResponse:
        """Return inventory/return alerts + open ticket backlog for n8n alerting."""
        alerts = await self._toolkit.check_inventory_alerts(
            shop_id=shop_id,
            low_stock_threshold=low_stock_threshold,
            high_return_threshold=high_return_threshold,
        )
        async with self._container.postgres.session() as session:
            stmt = select(HandoffTicket).where(HandoffTicket.status == "open")
            if shop_id:
                stmt = stmt.where(HandoffTicket.shop_id == shop_id)
            open_tickets = len(list((await session.execute(stmt)).scalars().all()))

        summary = dict(alerts["summary"])
        has_alerts = (
            summary["stockout_risk_count"] > 0
            or summary["slow_moving_count"] > 0
            or summary["high_return_count"] > 0
            or open_tickets > 0
        )

        lines = [
            f"### 电商经营巡检告警（范围: {shop_id or 'ALL'}）",
            f"- 断货风险：**{summary['stockout_risk_count']}** 款",
            f"- 滞销风险：**{summary['slow_moving_count']}** 款",
            f"- 高退货率异常：**{summary['high_return_count']}** 款",
            f"- 待处理人工工单：**{open_tickets}** 条",
        ]
        for item in alerts["stockout_risk"][:5]:
            lines.append(
                f"  - [断货预警] `{item['product_id']}` {item['title']}："
                f"剩余库存 {item['stock']}，预计可售 {item['est_days_of_supply']} 天"
            )
        for item in alerts["high_return"][:5]:
            lines.append(
                f"  - [高退货预警] `{item['product_id']}` {item['title']}："
                f"30日退货率 {item['return_rate_30d'] * 100:.1f}%"
            )

        return OpsAlertsResponse(
            shop_id=shop_id,
            has_alerts=has_alerts,
            open_tickets=open_tickets,
            summary=summary,
            stockout_risk=alerts["stockout_risk"],
            slow_moving=alerts["slow_moving"],
            high_return=alerts["high_return"],
            markdown="\n".join(lines),
        )
