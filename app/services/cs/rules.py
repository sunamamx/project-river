"""Deterministic Gate 1, Gate 2, and Gate 4 anti-hallucination rules (zero LLM cost)."""

import re
from dataclasses import dataclass

# Explicit human handoff phrases (NEVER match standalone "客服" to avoid false positives
# on normal queries like "客服在吗，170穿什么码")
EXPLICIT_HUMAN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(转人工|找人工|人工客服|真人在吗|叫人工|换人工|要人工|请人工)"),
)

# High-risk complaint / bargain / claim / order-modification keywords -> immediate handoff
HIGH_RISK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(投诉|工商|315|消协|差评|给差评|改价|便宜点|少一点|抹零|少发|漏发|破损|坏了|发错货|寄错了|赔偿|赔钱|假货|举报)"
    ),
    re.compile(r"(改地址|修改地址|改收货|换地址|取消订单|拦截快递|退差价)"),
)

# Pure polite greetings / acknowledgements (only when short and without business keywords)
PURE_GREETING_RE = re.compile(
    r"^(你好|您好|在吗|在不在|哈喽|hello|hi|谢谢|感谢|好的|嗯嗯|收到|拜拜|再见)[啊呀吗呢啦哦~！!。.？?\s]*$",
    re.IGNORECASE,
)

# Order ID extraction patterns (e.g. ORD-20261223-001, KS2026..., DY2026..., or 10-20 digits)
ORDER_ID_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(ORD-[A-Z0-9-]+)\b", re.IGNORECASE),
    re.compile(r"\b((?:KS|DY)[A-Z0-9-]{6,24})\b", re.IGNORECASE),
    re.compile(r"(?<!\d)(\d{10,20})(?!\d)"),
)

# Signals that the buyer is asking about a specific order or its logistics status
ORDER_QUERY_RE = re.compile(
    r"(我的订单|查订单|查一下订单|订单状态|物流|快递到哪|到哪了|单号|运单号|催单|发货了吗|发没发|什么时候发|揽收|派送|签收|查物流)"
)

# General logistics policy questions (should be answered by KB, not blocked by missing order)
GENERAL_LOGISTICS_POLICY_RE = re.compile(
    r"(发什么快递|用什么快递|哪个快递|包邮吗|多久发货|几天发货|偏远地区|新疆|西藏|港澳台|运费险|退货运费)"
)

# Forbidden promises in LLM output (Gate 4 post-validation)
FORBIDDEN_PROMISE_RE = re.compile(
    r"(包赔|帮您改价|帮你改价|给您改价|一定能穿|绝对不缩水|保证不掉色|绝对不会|100%不|私下转账|加我微信|加微信)"
)

VALID_INTENTS: frozenset[str] = frozenset(
    {
        "product_spec",
        "size_fit",
        "logistics",
        "after_sales_policy",
        "promotion",
        "order_issue",
        "complaint_bargain",
        "chitchat_other",
    }
)


@dataclass(frozen=True)
class Gate1Result:
    """Outcome of deterministic Gate 1 rule screening."""

    action: str  # "pass" | "handoff" | "greeting"
    intent: str
    risk_level: str
    trigger_reason: str | None = None
    matched_keyword: str | None = None


def evaluate_gate1(text: str) -> Gate1Result:
    """Run Gate 1 hard rules before any embedding, Milvus, or LLM call."""
    cleaned = text.strip()
    if not cleaned:
        return Gate1Result(
            action="greeting",
            intent="chitchat_other",
            risk_level="LOW",
        )

    for pattern in EXPLICIT_HUMAN_PATTERNS:
        m = pattern.search(cleaned)
        if m:
            return Gate1Result(
                action="handoff",
                intent="chitchat_other",
                risk_level="MEDIUM",
                trigger_reason="user_requested",
                matched_keyword=m.group(0),
            )

    for pattern in HIGH_RISK_PATTERNS:
        m = pattern.search(cleaned)
        if m:
            kw = m.group(0)
            intent = (
                "order_issue"
                if any(k in kw for k in ("地址", "取消订单", "拦截"))
                else "complaint_bargain"
            )
            return Gate1Result(
                action="handoff",
                intent=intent,
                risk_level="HIGH",
                trigger_reason="high_risk_rule",
                matched_keyword=kw,
            )

    if len(cleaned) <= 16 and PURE_GREETING_RE.match(cleaned):
        return Gate1Result(
            action="greeting",
            intent="chitchat_other",
            risk_level="LOW",
        )

    return Gate1Result(action="pass", intent="unknown", risk_level="LOW")


def extract_order_id(text: str) -> str | None:
    """Extract an order ID from buyer message text if present."""
    for pattern in ORDER_ID_PATTERNS:
        m = pattern.search(text)
        if m:
            return m.group(1).upper()
    return None


def is_specific_order_query(text: str, explicit_order_id: str | None = None) -> bool:
    """Return True if the buyer is asking about a specific personal order/shipment."""
    if explicit_order_id:
        return True
    if extract_order_id(text):
        return True
    # General shipping policy queries ("发什么快递", "新疆包邮吗") belong to KB, not Gate 2
    if GENERAL_LOGISTICS_POLICY_RE.search(text) and not re.search(
        r"(我的订单|单号|到哪了|催单|签收|派送|查物流)", text
    ):
        return False
    return bool(ORDER_QUERY_RE.search(text))


def find_forbidden_promise(answer: str) -> str | None:
    """Return the matched forbidden promise phrase if LLM output violates safety rules."""
    m = FORBIDDEN_PROMISE_RE.search(answer)
    return m.group(0) if m else None
