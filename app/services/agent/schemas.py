"""Pydantic schemas for the Ops Agent Hub."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class AgentHistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class AgentChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    shop_id: str | None = Field(default=None, max_length=32)
    history: list[AgentHistoryTurn] = Field(default_factory=list, max_length=12)


class ToolCallTrace(BaseModel):
    step: int
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result_summary: str
    latency_ms: float
    ok: bool = True


class AgentChatResponse(BaseModel):
    answer: str
    tool_traces: list[ToolCallTrace] = Field(default_factory=list)
    steps_used: int = 0
    degraded: bool = False
    trace_id: str | None = None
    latency_ms: int = 0
