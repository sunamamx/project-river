"""Tests for MiniMax OpenAI-compatible adaptations in LLMClient."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from openai import BadRequestError

from app.core.config import Settings
from app.core.llm import LLMClient, extract_json_object, strip_think_tags


def test_strip_think_tags_and_extract_json() -> None:
    raw = '<think>分析一下 {不是json}</think>\n```json\n{"answer": "包邮", "confidence": 0.92}\n```'
    assert strip_think_tags(raw).startswith("```json")
    parsed = extract_json_object(raw)
    assert parsed["answer"] == "包邮"
    assert parsed["confidence"] == 0.92


@pytest.mark.asyncio
async def test_minimax_params_and_json_fallback() -> None:
    settings = Settings(
        llm_base_url="https://api.minimax.cn/v1",
        llm_api_key="test-key",
        llm_model="MiniMax-M3.1-Flash",
        llm_reasoning_effort="low",
    )
    fake_openai = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=AsyncMock())
        )
    )
    req = httpx.Request("POST", "https://api.minimax.cn/v1/chat/completions")
    bad_req = BadRequestError(
        "response_format unsupported",
        response=httpx.Response(400, request=req),
        body=None,
    )
    ok_resp = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content='<think>ok</think>{"ok": true}')
            )
        ]
    )
    fake_openai.chat.completions.create.side_effect = [bad_req, ok_resp]

    client = LLMClient(settings=settings, client=fake_openai)  # type: ignore[arg-type]
    result = await client.chat_json(
        [{"role": "user", "content": "hi"}],
        temperature=0.0,
        max_tokens=512,
    )
    assert result == {"ok": True}
    assert fake_openai.chat.completions.create.await_count == 2

    first_kwargs = fake_openai.chat.completions.create.await_args_list[0].kwargs
    assert first_kwargs["temperature"] == 1.0
    assert first_kwargs["top_p"] == 0.95
    assert "max_completion_tokens" not in first_kwargs
    assert "max_tokens" not in first_kwargs
    assert first_kwargs["extra_body"] == {"reasoning_split": True}
    assert first_kwargs["reasoning_effort"] == "low"
    assert first_kwargs["response_format"] == {"type": "json_object"}

    second_kwargs = fake_openai.chat.completions.create.await_args_list[1].kwargs
    assert "response_format" not in second_kwargs
