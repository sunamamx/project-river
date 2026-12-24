"""Async OpenAI-compatible LLM client wrapper."""

import json
import re
import time
from typing import Any

from openai import AsyncOpenAI, BadRequestError, NotFoundError

from app.core.config import Settings
from app.core.schemas import DependencyStatus

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_think_tags(raw_text: str) -> str:
    """Remove inline <think>...</think> reasoning blocks emitted by reasoning models."""
    if not raw_text:
        return ""
    return _THINK_BLOCK_RE.sub("", raw_text).strip()


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from LLM output, tolerating think tags, markdown fences and prose."""
    cleaned = strip_think_tags(raw_text)
    match = _JSON_FENCE_RE.search(cleaned)
    if match:
        cleaned = match.group(1).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object from LLM, got {type(data).__name__}")
    return data


class LLMClient:
    """Wrapper over AsyncOpenAI for chat completions and structured JSON generation."""

    def __init__(self, settings: Settings, client: AsyncOpenAI | None = None) -> None:
        self._settings = settings
        self._owns_client = client is None
        self._client = client

    @property
    def configured(self) -> bool:
        return self._settings.llm_configured

    @property
    def client(self) -> AsyncOpenAI:
        if not self.configured and self._client is None:
            raise RuntimeError("LLM_API_KEY is not configured")
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self._settings.llm_api_key,
                base_url=self._settings.llm_base_url,
                timeout=self._settings.llm_timeout_seconds,
                max_retries=2,
            )
        return self._client

    @property
    def _is_minimax(self) -> bool:
        return "minimax" in self._settings.llm_base_url.lower()

    async def chat_completion(
        self,
        messages: list[dict[str, Any]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> Any:
        if self._is_minimax:
            kwargs: dict[str, Any] = {
                "model": self._settings.llm_model,
                "messages": messages,
                "temperature": 1.0,
                "top_p": 0.95,
                "extra_body": {"reasoning_split": True},
            }
            if self._settings.llm_max_completion_tokens is not None:
                kwargs["max_completion_tokens"] = self._settings.llm_max_completion_tokens
            effort = self._settings.llm_reasoning_effort.strip().lower()
            if effort in {"low", "medium", "high", "xhigh", "max"}:
                kwargs["reasoning_effort"] = effort
        else:
            kwargs = {
                "model": self._settings.llm_model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        if tools:
            kwargs["tools"] = tools
        if response_format:
            kwargs["response_format"] = response_format
        return await self.client.chat.completions.create(**kwargs)

    async def chat_json(
        self,
        messages: list[dict[str, Any]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> dict[str, Any]:
        try:
            resp = await self.chat_completion(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )
        except BadRequestError:
            resp = await self.chat_completion(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format=None,
            )
        content = resp.choices[0].message.content or ""
        return extract_json_object(content)

    async def health_check(self) -> DependencyStatus:
        start = time.perf_counter()
        if not self.configured and self._client is None:
            return DependencyStatus(
                status="not_configured",
                latency_ms=0.0,
                detail="LLM_API_KEY is empty",
                meta={
                    "base_url": self._settings.llm_base_url,
                    "model": self._settings.llm_model,
                },
            )
        try:
            models = await self.client.models.list()
            latency = round((time.perf_counter() - start) * 1000, 2)
            return DependencyStatus(
                status="ok",
                latency_ms=latency,
                meta={
                    "base_url": self._settings.llm_base_url,
                    "model": self._settings.llm_model,
                    "probe": "models_list",
                    "models_visible": len(models.data) if getattr(models, "data", None) else 0,
                },
            )
        except NotFoundError:
            latency = round((time.perf_counter() - start) * 1000, 2)
            return DependencyStatus(
                status="ok",
                latency_ms=latency,
                detail="Provider does not expose /models; API key is configured",
                meta={
                    "base_url": self._settings.llm_base_url,
                    "model": self._settings.llm_model,
                    "probe": "models_endpoint_unsupported",
                },
            )
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            latency = round((time.perf_counter() - start) * 1000, 2)
            if status_code in (404, 405):
                return DependencyStatus(
                    status="ok",
                    latency_ms=latency,
                    detail="Provider does not expose /models; API key is configured",
                    meta={
                        "base_url": self._settings.llm_base_url,
                        "model": self._settings.llm_model,
                        "probe": "models_endpoint_unsupported",
                    },
                )
            return DependencyStatus(
                status="error",
                latency_ms=latency,
                detail=f"{type(exc).__name__}: {exc}",
                meta={
                    "base_url": self._settings.llm_base_url,
                    "model": self._settings.llm_model,
                },
            )

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.close()
            self._client = None
