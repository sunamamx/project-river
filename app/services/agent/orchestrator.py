"""Ops Agent orchestrator with bounded OpenAI Tool Calling (max 4 steps) and safe degradation."""

import json
import logging
import re
import time
from typing import Any

from app.core.container import AppContainer
from app.core.llm import strip_think_tags
from app.services.agent.schemas import AgentChatRequest, AgentChatResponse, ToolCallTrace
from app.services.agent.tools import OPENAI_TOOL_DEFINITIONS, OpsAgentToolkit

logger = logging.getLogger(__name__)

MAX_TOOL_STEPS = 4

OPS_AGENT_SYSTEM_PROMPT = """\
你是服务「东阳渠锦贸易有限公司」旗下 6 家店铺的「电商经营总控 AI 助手」。
你拥有 7 个只读分析、测算与企业知识检索工具，可实时查询 PostgreSQL 与 Milvus：
1. search_products_hybrid：语义+条件找商品
2. analyze_hot_products：爆品与潜力款综合评分
3. check_inventory_alerts：断货/滞销/高退货预警巡检
4. simulate_pricing_margin：调价毛利与盈亏平衡测算
5. query_order_logistics：订单与物流状态查询
6. get_cs_quality_summary：客服自动回复率、闭环率、首响耗时与拒答原因汇总
7. search_company_knowledge：检索公司简介、考勤/报销/绩效/客服SOP制度、
   历年618/双十一活动复盘、部门组织架构与员工岗位通讯录

规则：
- 严禁编造销量、库存、成本、毛利、订单、客服指标或公司制度/活动/人员信息，
  必须先调用工具获取真实数据。
- 所有操作均为只读分析，如运营人员要求调价/下架/改库存，仅输出测算结果与可执行建议方案，
  明确说明「需人工确认后在店铺后台操作」。
- 引用企业知识库文档时，若工具返回了 file_name、section 或 page_no，
  请在答复中标注出处（如文件名、章节或第N页）。
- 回复请使用简洁、结构化的中文，突出关键数据与可执行动作。"""

_PRODUCT_ID_RE = re.compile(r"\b(?:KS|DY)-[A-Z]-\d{3}\b", re.IGNORECASE)
_ORDER_ID_RE = re.compile(r"\b(?:KS|DY)\d{8,16}\b|\bORD-[A-Z0-9-]{4,20}\b", re.IGNORECASE)
_PRICE_RE = re.compile(r"(?:到|为|定为|调到|降到|涨到|价格|售价)?\s*(\d+(?:\.\d{1,2})?)\s*元")


def _summarize_tool_result(data: dict[str, Any], max_len: int = 240) -> str:
    raw = json.dumps(data, ensure_ascii=False)
    return raw if len(raw) <= max_len else raw[: max_len - 3] + "..."


class OpsAgentOrchestrator:
    """Runs bounded OpenAI Tool Calling for store operations, with offline fallback."""

    def __init__(
        self,
        container: AppContainer,
        toolkit: OpsAgentToolkit | None = None,
    ) -> None:
        self._container = container
        self._toolkit = toolkit or OpsAgentToolkit(container)

    async def chat(self, req: AgentChatRequest) -> AgentChatResponse:
        start = time.perf_counter()
        if not self._container.settings.llm_configured:
            return await self._degraded_chat(req, start=start, reason="LLM_API_KEY 未配置")

        messages: list[dict[str, Any]] = [{"role": "system", "content": OPS_AGENT_SYSTEM_PROMPT}]
        if req.shop_id:
            messages.append(
                {
                    "role": "system",
                    "content": f"当前运营人员选定的默认店铺上下文：shop_id={req.shop_id}。",
                }
            )
        for turn in req.history[-8:]:
            messages.append({"role": turn.role, "content": turn.content})
        messages.append({"role": "user", "content": req.message})

        traces: list[ToolCallTrace] = []
        steps_used = 0
        answer = ""

        try:
            for step in range(1, MAX_TOOL_STEPS + 1):
                resp = await self._container.llm.chat_completion(
                    messages=messages,
                    temperature=0.2,
                    max_tokens=1024,
                    tools=OPENAI_TOOL_DEFINITIONS,
                )
                msg = resp.choices[0].message
                tool_calls = getattr(msg, "tool_calls", None) or []

                if not tool_calls:
                    answer = strip_think_tags(msg.content or "")
                    break

                steps_used = step
                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in tool_calls
                    ],
                }
                messages.append(assistant_msg)

                for tc in tool_calls:
                    t_name = tc.function.name
                    try:
                        parsed_args = json.loads(tc.function.arguments or "{}")
                        if not isinstance(parsed_args, dict):
                            parsed_args = {}
                    except json.JSONDecodeError:
                        parsed_args = {}

                    t_start = time.perf_counter()
                    ok = True
                    try:
                        result = await self._toolkit.execute(t_name, parsed_args)
                        if isinstance(result, dict) and "error" in result:
                            ok = False
                    except Exception as exc:
                        ok = False
                        result = {"error": f"{type(exc).__name__}: {exc}"}
                    t_ms = round((time.perf_counter() - t_start) * 1000, 2)

                    traces.append(
                        ToolCallTrace(
                            step=step,
                            tool_name=t_name,
                            arguments=parsed_args,
                            result_summary=_summarize_tool_result(result),
                            latency_ms=t_ms,
                            ok=ok,
                        )
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )

            # If loop exhausted MAX_TOOL_STEPS without final text answer, force summary call
            if not answer:
                final_resp = await self._container.llm.chat_completion(
                    messages=messages,
                    temperature=0.2,
                    max_tokens=1024,
                    tools=None,
                )
                answer = strip_think_tags(final_resp.choices[0].message.content or "")

        except Exception as exc:
            logger.warning("Ops Agent LLM failed, falling back to deterministic tools: %s", exc)
            return await self._degraded_chat(
                req,
                start=start,
                reason=f"LLM 调用异常（{type(exc).__name__}）",
            )

        latency_ms = int((time.perf_counter() - start) * 1000)
        trace_id = self._container.langfuse.record_trace(
            name="ops_agent_chat",
            input_data={"message": req.message, "shop_id": req.shop_id},
            output_data={"steps_used": steps_used, "tools": [t.tool_name for t in traces]},
            metadata={"latency_ms": latency_ms, "degraded": False},
        )
        return AgentChatResponse(
            answer=answer or "已完成数据查询，请查看工具返回明细。",
            tool_traces=traces,
            steps_used=steps_used,
            degraded=False,
            trace_id=trace_id,
            latency_ms=latency_ms,
        )

    async def _degraded_chat(
        self,
        req: AgentChatRequest,
        *,
        start: float,
        reason: str,
    ) -> AgentChatResponse:
        """Rule-routed read-only tool execution when LLM is unavailable/unconfigured."""
        text = req.message
        planned: list[tuple[str, dict[str, Any]]] = []

        extra_note = ""
        if any(k in text for k in ("毛利", "定价", "调价", "降价", "盈亏")):
            pid_m = _PRODUCT_ID_RE.search(text)
            price_m = _PRICE_RE.search(text)
            pid = pid_m.group(0).upper() if pid_m else "KS-A-001"
            price = float(price_m.group(1)) if price_m else 99.0
            if not pid_m or not price_m:
                extra_note = (
                    f"（未识别到完整商品编号或目标售价，以下按示例 {pid} @ {price} 元测算；"
                    "可指定如「测算 DY-O-001 降价到 229 元」）"
                )
            planned.append(("simulate_pricing_margin", {"product_id": pid, "target_price": price}))
        elif any(k in text for k in ("订单", "物流", "快递", "运单")):
            oid_m = _ORDER_ID_RE.search(text)
            args: dict[str, Any] = {}
            if oid_m:
                args["order_id"] = oid_m.group(0).upper()
            elif req.shop_id:
                args["shop_id"] = req.shop_id
            planned.append(("query_order_logistics", args))
        elif any(k in text for k in ("客服", "拒答", "闭环", "回复率", "首响", "工单")):
            args = {"days": 7}
            if req.shop_id:
                args["shop_id"] = req.shop_id
            planned.append(("get_cs_quality_summary", args))
        elif any(k in text for k in ("库存", "断货", "滞销", "退货", "预警")):
            args = {}
            if req.shop_id:
                args["shop_id"] = req.shop_id
            planned.append(("check_inventory_alerts", args))
        elif any(k in text for k in ("爆品", "热卖", "畅销", "选品", "排行")):
            args = {"limit": 5}
            if req.shop_id:
                args["shop_id"] = req.shop_id
            planned.append(("analyze_hot_products", args))
        elif any(
            k in text
            for k in (
                "公司",
                "渠锦",
                "制度",
                "考勤",
                "报销",
                "审批",
                "绩效",
                "休假",
                "年假",
                "活动",
                "618",
                "双十一",
                "双11",
                "复盘",
                "员工",
                "人员",
                "通讯录",
                "组织架构",
                "负责",
                "总监",
                "经理",
                "组长",
                "主管",
            )
        ):
            planned.append(("search_company_knowledge", {"query": text, "top_k": 5}))
        else:
            args = {"query": text, "top_k": 5}
            if req.shop_id:
                args["shop_id"] = req.shop_id
            planned.append(("search_products_hybrid", args))

        traces: list[ToolCallTrace] = []
        lines: list[str] = [f"【降级直连工具模式：{reason}】已为您执行实时只读数据查询："]
        if extra_note:
            lines.append(extra_note)
        lines.append("")
        for step, (tool_name, args) in enumerate(planned, start=1):
            t_start = time.perf_counter()
            ok = True
            try:
                res = await self._toolkit.execute(tool_name, args)
                if isinstance(res, dict) and "error" in res:
                    ok = False
            except Exception as exc:
                ok = False
                res = {"error": f"{type(exc).__name__}: {exc}"}
            t_ms = round((time.perf_counter() - t_start) * 1000, 2)
            traces.append(
                ToolCallTrace(
                    step=step,
                    tool_name=tool_name,
                    arguments=args,
                    result_summary=_summarize_tool_result(res),
                    latency_ms=t_ms,
                    ok=ok,
                )
            )
            lines.append(f"- `{tool_name}`：{json.dumps(res, ensure_ascii=False)}")

        latency_ms = int((time.perf_counter() - start) * 1000)
        return AgentChatResponse(
            answer="\n".join(lines),
            tool_traces=traces,
            steps_used=len(traces),
            degraded=True,
            latency_ms=latency_ms,
        )
