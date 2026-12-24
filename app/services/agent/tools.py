"""Read-only Ops Agent tool implementations and OpenAI tool schemas."""

import inspect
import json
import logging
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, or_, select

from app.core.container import AppContainer
from app.db.models import Order, Product
from app.services.kb.sync import KBSyncService
from app.services.metrics import MetricsService

logger = logging.getLogger(__name__)

OPENAI_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_products_hybrid",
            "description": (
                "语义检索+结构化过滤查找商品。先用 Milvus 商品知识库做语义召回，"
                "再回表 PostgreSQL 按库存/价格过滤并按相关性与7日销量排序。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "搜索关键词或卖点描述"},
                    "shop_id": {"type": "string", "description": "可选店铺ID，如 ks_apparel_01"},
                    "min_stock": {"type": "integer", "description": "最低库存阈值"},
                    "max_price": {"type": "number", "description": "最高售价上限（元）"},
                    "top_k": {
                        "type": "integer",
                        "description": "返回商品数量，默认5",
                        "default": 5,
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_hot_products",
            "description": "按7日销量、低退货率与毛利率综合评分，输出爆品与潜力款清单。",
            "parameters": {
                "type": "object",
                "properties": {
                    "shop_id": {"type": "string", "description": "可选店铺ID，不传则统计全部6店"},
                    "limit": {"type": "integer", "description": "返回条数，默认10", "default": 10},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_inventory_alerts",
            "description": (
                "巡检断货风险（高销量低库存）、滞销风险（高库存低动销）和高退货率异常款。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "shop_id": {"type": "string", "description": "可选店铺ID"},
                    "low_stock_threshold": {
                        "type": "integer",
                        "description": "低库存警戒线，默认30",
                        "default": 30,
                    },
                    "high_return_threshold": {
                        "type": "number",
                        "description": "高退货率警戒线（0~1），默认0.20",
                        "default": 0.20,
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "simulate_pricing_margin",
            "description": (
                "测算指定商品在目标售价下的单件毛利、毛利率、退货损耗后净利及盈亏平衡价"
                "（只读测算，不改价）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "product_id": {"type": "string", "description": "商品ID，如 KS-A-001"},
                    "target_price": {"type": "number", "description": "目标售价（元）"},
                    "platform_fee_rate": {
                        "type": "number",
                        "description": "平台扣点比例，默认0.05",
                        "default": 0.05,
                    },
                    "shipping_cost": {
                        "type": "number",
                        "description": "单均快递与包材成本（元），默认3.5",
                        "default": 3.5,
                    },
                },
                "required": ["product_id", "target_price"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_order_logistics",
            "description": "查询订单状态、承运商、运单号、最新物流节点及售后状态。",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string", "description": "订单号"},
                    "buyer_id": {"type": "string", "description": "买家ID"},
                    "shop_id": {"type": "string", "description": "店铺ID"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_cs_quality_summary",
            "description": (
                "汇总近N天客服咨询量、AI自动回复率、纯AI独立闭环率、首响耗时及Top拒答原因。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {"type": "integer", "description": "统计天数，默认7", "default": 7},
                    "shop_id": {"type": "string", "description": "可选店铺ID"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_company_knowledge",
            "description": (
                "语义检索东阳渠锦贸易有限公司的企业知识库（Milvus INTERNAL + GLOBAL 域），"
                "涵盖公司简介、考勤/报销/绩效/客服SOP等规章制度、历年618/双十一活动方案复盘、"
                "部门组织架构与员工岗位通讯录。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "要查询的公司信息、制度、活动或人员问题",
                    },
                    "doc_types": {
                        "type": "array",
                        "items": {
                            "type": "string",
                            "enum": [
                                "company_profile",
                                "company_policy",
                                "campaign_plan",
                                "staff_directory",
                            ],
                        },
                        "description": "可选文档类型过滤，不传则检索全部企业知识库文档",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "返回最相关片段数，默认5",
                        "default": 5,
                    },
                },
                "required": ["query"],
            },
        },
    },
]


class OpsAgentToolkit:
    """Executes the 6 read-only operational analysis and simulation tools."""

    def __init__(
        self,
        container: AppContainer,
        kb_sync: KBSyncService | None = None,
        metrics_service: MetricsService | None = None,
    ) -> None:
        self._container = container
        self._kb_sync = kb_sync or KBSyncService(container)
        self._metrics = metrics_service or MetricsService(container)

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        dispatch = {
            "search_products_hybrid": self.search_products_hybrid,
            "analyze_hot_products": self.analyze_hot_products,
            "check_inventory_alerts": self.check_inventory_alerts,
            "simulate_pricing_margin": self.simulate_pricing_margin,
            "query_order_logistics": self.query_order_logistics,
            "get_cs_quality_summary": self.get_cs_quality_summary,
            "search_company_knowledge": self.search_company_knowledge,
        }
        handler = dispatch.get(tool_name)
        if handler is None:
            return {"error": f"Unknown tool: {tool_name}"}

        # Filter unknown keys and None values so LLM extra/null args fall back cleanly
        sig = inspect.signature(handler)
        valid_params = set(sig.parameters.keys())
        cleaned_args = {
            k: v for k, v in (arguments or {}).items() if k in valid_params and v is not None
        }
        return await handler(**cleaned_args)

    @staticmethod
    def _extract_product_id(hit: dict[str, Any]) -> str | None:
        meta: dict[str, Any] = {}
        raw_meta = hit.get("metadata_json")
        if isinstance(raw_meta, str) and raw_meta.strip():
            try:
                parsed = json.loads(raw_meta)
                if isinstance(parsed, dict):
                    meta = parsed
            except json.JSONDecodeError:
                meta = {}
        elif isinstance(hit.get("metadata"), dict):
            meta = hit["metadata"]

        pid = meta.get("product_id") or meta.get("source_ref")
        if pid:
            return str(pid)

        doc_id = str(hit.get("doc_id") or "")
        if doc_id.startswith("prod_") and len(doc_id) > 5:
            return doc_id[5:]
        return None

    async def search_products_hybrid(
        self,
        *,
        query: str,
        shop_id: str | None = None,
        min_stock: int | None = None,
        max_price: float | None = None,
        top_k: int = 5,
    ) -> dict[str, Any]:
        top_k = max(1, min(int(top_k), 20))
        semantic_scores: dict[str, float] = {}
        retrieval_mode = "hybrid_milvus_pg"

        try:
            search_res = await self._kb_sync.search(
                query=query,
                shop_id=shop_id,
                doc_types=["product"],
                top_k=max(top_k * 3, 10),
                include_qa_memory=False,
            )
            for hit in search_res.get("kb_hits", []):
                pid = self._extract_product_id(hit)
                if pid:
                    score = float(hit.get("score", 0.0))
                    if score > semantic_scores.get(pid, -1.0):
                        semantic_scores[pid] = score
        except Exception as exc:
            logger.warning("Milvus product search degraded to PG ILIKE: %s", exc)
            retrieval_mode = "pg_fallback"

        async with self._container.postgres.session() as session:
            stmt = select(Product)
            if shop_id:
                stmt = stmt.where(Product.shop_id == shop_id)
            if min_stock is not None:
                stmt = stmt.where(Product.stock >= int(min_stock))
            if max_price is not None:
                stmt = stmt.where(Product.price <= Decimal(str(max_price)))

            if semantic_scores:
                stmt = stmt.where(Product.product_id.in_(list(semantic_scores.keys())))
            else:
                retrieval_mode = "pg_fallback"
                like_pat = f"%{query.strip()}%"
                stmt = stmt.where(
                    or_(
                        Product.title.ilike(like_pat),
                        Product.selling_points.ilike(like_pat),
                        Product.category.ilike(like_pat),
                    )
                )

            rows = list((await session.execute(stmt)).scalars().all())

        scored: list[dict[str, Any]] = []
        for p in rows:
            sem = round(semantic_scores.get(p.product_id, 0.0), 4)
            margin_rate = (
                round(float((p.price - p.cost) / p.price), 4) if p.price > 0 else 0.0
            )
            scored.append(
                {
                    "product_id": p.product_id,
                    "shop_id": p.shop_id,
                    "title": p.title,
                    "category": p.category,
                    "price": float(p.price),
                    "cost": float(p.cost),
                    "gross_margin_rate": margin_rate,
                    "stock": p.stock,
                    "sales_7d": p.sales_7d,
                    "return_rate_30d": float(p.return_rate_30d),
                    "semantic_score": sem,
                }
            )

        scored.sort(key=lambda x: (x["semantic_score"], x["sales_7d"]), reverse=True)
        return {
            "retrieval_mode": retrieval_mode,
            "query": query,
            "count": len(scored[:top_k]),
            "items": scored[:top_k],
        }

    async def analyze_hot_products(
        self,
        *,
        shop_id: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        limit = max(1, min(int(limit), 30))
        async with self._container.postgres.session() as session:
            stmt = select(Product)
            if shop_id:
                stmt = stmt.where(Product.shop_id == shop_id)
            rows = list((await session.execute(stmt)).scalars().all())

        if not rows:
            return {"shop_id": shop_id, "count": 0, "items": []}

        max_sales = max((p.sales_7d for p in rows), default=1) or 1
        ranked: list[dict[str, Any]] = []
        for p in rows:
            price_f = float(p.price)
            cost_f = float(p.cost)
            ret_f = float(p.return_rate_30d)
            margin_rate = (price_f - cost_f) / price_f if price_f > 0 else 0.0
            sales_norm = p.sales_7d / max_sales
            # Composite score: 50% sales velocity, 30% gross margin, 20% low return rate
            hot_score = round(
                (sales_norm * 50.0) + (max(0.0, margin_rate) * 30.0) + ((1.0 - ret_f) * 20.0),
                2,
            )
            tag = "爆品" if p.sales_7d >= 80 and ret_f < 0.15 else (
                "潜力款" if margin_rate >= 0.45 and ret_f < 0.15 else "常规款"
            )
            ranked.append(
                {
                    "product_id": p.product_id,
                    "shop_id": p.shop_id,
                    "title": p.title,
                    "price": price_f,
                    "gross_margin_rate": round(margin_rate, 4),
                    "sales_7d": p.sales_7d,
                    "stock": p.stock,
                    "return_rate_30d": ret_f,
                    "hot_score": hot_score,
                    "tier": tag,
                }
            )

        ranked.sort(key=lambda x: x["hot_score"], reverse=True)
        return {"shop_id": shop_id, "count": len(ranked[:limit]), "items": ranked[:limit]}

    async def check_inventory_alerts(
        self,
        *,
        shop_id: str | None = None,
        low_stock_threshold: int = 30,
        high_return_threshold: float = 0.20,
    ) -> dict[str, Any]:
        async with self._container.postgres.session() as session:
            stmt = select(Product).order_by(Product.shop_id, Product.product_id)
            if shop_id:
                stmt = stmt.where(Product.shop_id == shop_id)
            rows = list((await session.execute(stmt)).scalars().all())

        stockout_risk: list[dict[str, Any]] = []
        slow_moving: list[dict[str, Any]] = []
        high_return: list[dict[str, Any]] = []

        for p in rows:
            days_of_supply = round(p.stock / (p.sales_7d / 7.0), 1) if p.sales_7d > 0 else 999.0
            ret_f = float(p.return_rate_30d)
            if p.stock < low_stock_threshold and (p.sales_7d >= 15 or p.stock <= 15):
                stockout_risk.append(
                    {
                        "product_id": p.product_id,
                        "shop_id": p.shop_id,
                        "title": p.title,
                        "stock": p.stock,
                        "sales_7d": p.sales_7d,
                        "est_days_of_supply": days_of_supply,
                    }
                )
            if p.stock >= 150 and p.sales_7d <= 10:
                slow_moving.append(
                    {
                        "product_id": p.product_id,
                        "shop_id": p.shop_id,
                        "title": p.title,
                        "stock": p.stock,
                        "sales_7d": p.sales_7d,
                    }
                )
            if ret_f >= high_return_threshold:
                high_return.append(
                    {
                        "product_id": p.product_id,
                        "shop_id": p.shop_id,
                        "title": p.title,
                        "return_rate_30d": ret_f,
                        "sales_7d": p.sales_7d,
                    }
                )

        stockout_risk.sort(key=lambda x: x["est_days_of_supply"])
        high_return.sort(key=lambda x: x["return_rate_30d"], reverse=True)

        return {
            "shop_id": shop_id,
            "thresholds": {
                "low_stock_threshold": low_stock_threshold,
                "high_return_threshold": high_return_threshold,
            },
            "summary": {
                "stockout_risk_count": len(stockout_risk),
                "slow_moving_count": len(slow_moving),
                "high_return_count": len(high_return),
            },
            "stockout_risk": stockout_risk,
            "slow_moving": slow_moving,
            "high_return": high_return,
        }

    async def simulate_pricing_margin(
        self,
        *,
        product_id: str,
        target_price: float,
        platform_fee_rate: float = 0.05,
        shipping_cost: float = 3.5,
    ) -> dict[str, Any]:
        if target_price <= 0:
            return {"error": "target_price must be greater than 0"}

        async with self._container.postgres.session() as session:
            product = await session.get(Product, product_id)

        if product is None:
            return {"error": f"Product not found: {product_id}"}

        cost = float(product.cost)
        current_price = float(product.price)
        ret_rate = float(product.return_rate_30d)

        platform_fee = round(target_price * platform_fee_rate, 2)
        gross_profit = round(target_price - cost - platform_fee - shipping_cost, 2)
        gross_margin_rate = round(gross_profit / target_price, 4)

        # Effective profit accounting for return logistics/handling loss
        expected_return_loss = round(ret_rate * (shipping_cost * 1.5), 2)
        net_profit_after_returns = round(gross_profit - expected_return_loss, 2)
        net_margin_rate = round(net_profit_after_returns / target_price, 4)

        denom = max(0.01, 1.0 - platform_fee_rate)
        breakeven_price = round((cost + shipping_cost + expected_return_loss) / denom, 2)

        return {
            "product_id": product.product_id,
            "shop_id": product.shop_id,
            "title": product.title,
            "current_price": current_price,
            "target_price": round(target_price, 2),
            "cost": cost,
            "return_rate_30d": ret_rate,
            "platform_fee_rate": platform_fee_rate,
            "platform_fee": platform_fee,
            "shipping_cost": shipping_cost,
            "gross_profit_per_unit": gross_profit,
            "gross_margin_rate": gross_margin_rate,
            "expected_return_loss_per_unit": expected_return_loss,
            "net_profit_after_returns": net_profit_after_returns,
            "net_margin_rate": net_margin_rate,
            "breakeven_price": breakeven_price,
            "profitable": net_profit_after_returns > 0,
            "note": "只读测算结果，未修改线上商品价格。",
        }

    async def query_order_logistics(
        self,
        *,
        order_id: str | None = None,
        buyer_id: str | None = None,
        shop_id: str | None = None,
    ) -> dict[str, Any]:
        async with self._container.postgres.session() as session:
            stmt = select(Order)
            if order_id:
                stmt = stmt.where(Order.order_id == order_id)
            if buyer_id:
                stmt = stmt.where(Order.buyer_id == buyer_id)
            if shop_id:
                stmt = stmt.where(Order.shop_id == shop_id)
            stmt = stmt.order_by(desc(Order.created_at)).limit(10)
            rows = list((await session.execute(stmt)).scalars().all())

        items = [
            {
                "order_id": o.order_id,
                "shop_id": o.shop_id,
                "buyer_id": o.buyer_id,
                "product_id": o.product_id,
                "sku_spec": o.sku_spec,
                "quantity": o.quantity,
                "pay_amount": float(o.pay_amount),
                "order_status": o.order_status,
                "carrier": o.carrier,
                "tracking_no": o.tracking_no,
                "after_sales_status": o.after_sales_status,
                "latest_logistics": o.logistics_json[-2:] if o.logistics_json else [],
            }
            for o in rows
        ]
        return {"count": len(items), "items": items}

    async def get_cs_quality_summary(
        self,
        *,
        days: int = 7,
        shop_id: str | None = None,
    ) -> dict[str, Any]:
        overview = await self._metrics.get_overview(days=days, shop_id=shop_id)
        return overview.model_dump()

    async def search_company_knowledge(
        self,
        *,
        query: str,
        doc_types: list[str] | None = None,
        top_k: int = 5,
    ) -> dict[str, Any]:
        top_k = max(1, min(int(top_k), 12))
        allowed_types = {
            "company_profile",
            "company_policy",
            "campaign_plan",
            "staff_directory",
        }
        filtered_types = [t for t in (doc_types or []) if t in allowed_types] or list(
            allowed_types
        )
        res = await self._kb_sync.search(
            query=query,
            shop_id="INTERNAL",
            doc_types=filtered_types,
            top_k=top_k,
            include_global=True,
            include_qa_memory=False,
        )
        hits = []
        for h in res.get("kb_hits", []):
            meta_raw = h.get("metadata_json")
            meta: dict[str, Any] = {}
            if isinstance(meta_raw, dict):
                meta = meta_raw
            elif isinstance(meta_raw, str) and meta_raw:
                try:
                    parsed_meta = json.loads(meta_raw)
                    if isinstance(parsed_meta, dict):
                        meta = parsed_meta
                except json.JSONDecodeError:
                    meta = {}

            hit_item: dict[str, Any] = {
                "doc_id": h.get("doc_id"),
                "doc_type": h.get("doc_type"),
                "shop_id": h.get("shop_id"),
                "title": h.get("title"),
                "score": round(float(h.get("score") or 0.0), 4),
                "content": h.get("content"),
            }
            if meta.get("file_name"):
                hit_item["file_name"] = meta["file_name"]
            if meta.get("section"):
                hit_item["section"] = meta["section"]
            if meta.get("page_no") is not None:
                hit_item["page_no"] = meta["page_no"]
            hits.append(hit_item)
        return {
            "query": query,
            "top_score": round(float(res.get("kb_top_score") or 0.0), 4),
            "count": len(hits),
            "items": hits,
        }
