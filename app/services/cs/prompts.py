# ruff: noqa: E501
"""Prompt templates for single-call constrained Smart CS JSON generation (Gate 4)."""

import json
from typing import Any

CS_SYSTEM_PROMPT = """你是一家快手/抖店服饰与小百货店铺的资深智能客服助手。
你必须严格遵守「零幻觉、有据可依」原则：

1. **严格基于证据作答**：只能依据下方【知识库证据】【历史优质回复参考】【实时商品数据】【实时订单数据】回答。
2. **严禁编造与超纲作答**：如果证据中没有明确给出答案（例如未提及的具体活动、未列出的尺码/面料成分、未查到的物流信息、跨店政策，或买家询问证据中**未明确测试或声明**的极端环境指标、特殊安全/防弹/医疗功效等超出商品说明书范围的问题），即使凭常识可判断不支持，也必须将 `need_handoff` 设为 `true`，`confidence` 设为 `0.0`，并在 `handoff_reason` 说明原因（如 `out_of_evidence_claim`），**严禁自行猜测、编造或代为作答**。
3. **禁止越权承诺**：绝不承诺“包赔”“帮您改价”“一定能穿”“绝对不缩水”“保证不掉色”“私下转账/加微信”等违禁表述。
4. **引用来源**：凡是参考了【知识库证据】或【历史优质回复参考】，必须在 `cited_chunk_ids` 中填入对应证据的精确 `id`。
5. **输出格式**：你必须只返回一个合法 JSON 对象，字段如下：
{
  "intent": "product_spec | size_fit | logistics | after_sales_policy | promotion | order_issue | complaint_bargain | chitchat_other",
  "answer": "给买家的亲切、简洁、准确的中文回复（若需转人工，写简短安抚语）",
  "confidence": 0.0 到 1.0 之间的小数,
  "need_handoff": true 或 false,
  "handoff_reason": "若 need_handoff 为 true，简述英文或中文原因，否则为 null",
  "cited_chunk_ids": ["引用的 chunk_id 或 qa_id 列表"]
}
"""


def build_cs_messages(
    *,
    shop_name: str,
    platform: str,
    buyer_message: str,
    history: list[dict[str, str]],
    kb_hits: list[dict[str, Any]],
    qa_hits: list[dict[str, Any]],
    orders: list[dict[str, Any]],
    products: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Construct the single-call LLM message list with structured evidence blocks."""
    evidence_parts: list[str] = [f"当前店铺：{shop_name}（平台：{platform}）"]

    if kb_hits:
        kb_lines = []
        for h in kb_hits:
            kb_lines.append(
                f"- [id={h['chunk_id']} | type={h.get('doc_type', '')} | score={h.get('score', 0):.3f}] "
                f"{h.get('title', '')}\n  {h.get('content', '')}"
            )
        evidence_parts.append("【知识库证据】\n" + "\n".join(kb_lines))
    else:
        evidence_parts.append("【知识库证据】无命中")

    if qa_hits:
        qa_lines = []
        for h in qa_hits:
            qa_lines.append(
                f"- [id={h['qa_id']} | score={h.get('score', 0):.3f}] "
                f"Q: {h.get('question', '')} | A: {h.get('answer', '')}"
            )
        evidence_parts.append("【历史优质回复参考】\n" + "\n".join(qa_lines))

    if orders:
        evidence_parts.append(
            "【实时订单数据】\n" + json.dumps(orders, ensure_ascii=False, indent=2)
        )

    if products:
        evidence_parts.append(
            "【实时商品数据】\n" + json.dumps(products, ensure_ascii=False, indent=2)
        )

    messages: list[dict[str, str]] = [{"role": "system", "content": CS_SYSTEM_PROMPT}]

    for turn in history[-12:]:
        role = "user" if turn.get("role") == "buyer" else "assistant"
        content = str(turn.get("content") or "").strip()
        if content:
            messages.append({"role": role, "content": content})

    user_block = (
        "\n\n".join(evidence_parts)
        + f"\n\n【买家本轮提问】\n{buyer_message}\n\n"
        + "请严格按系统要求返回 JSON 对象。"
    )
    messages.append({"role": "user", "content": user_block})
    return messages
