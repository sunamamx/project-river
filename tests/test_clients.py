"""Unit tests for EmbeddingClient, LLMClient, and LangfuseTracker (offline)."""

import httpx
import pytest

from app.core.config import Settings
from app.core.langfuse_client import LangfuseTracker
from app.core.llm import LLMClient, extract_json_object
from app.db.embedding import EmbeddingClient


def test_extract_json_object_plain_fenced_and_prose() -> None:
    assert extract_json_object('{"intent": "size_fit", "confidence": 0.9}') == {
        "intent": "size_fit",
        "confidence": 0.9,
    }
    fenced = '```json\n{"intent": "logistics", "need_handoff": false}\n```'
    assert extract_json_object(fenced) == {"intent": "logistics", "need_handoff": False}
    prose = '好的，分析结果如下：{"intent": "faq", "confidence": 0.85} 以上供参考。'
    assert extract_json_object(prose) == {"intent": "faq", "confidence": 0.85}


@pytest.mark.asyncio
async def test_embedding_client_embed_and_dim_check() -> None:
    settings = Settings(_env_file=None, embedding_dim=4)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/embeddings":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"index": 1, "embedding": [0.5, 0.5, 0.5, 0.5]},
                        {"index": 0, "embedding": [0.1, 0.2, 0.3, 0.4]},
                    ]
                },
            )
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, base_url="http://emb.local") as http_client:
        emb = EmbeddingClient(settings, http_client=http_client)
        vectors = await emb.embed_texts(["a", "b"])
        assert vectors == [[0.1, 0.2, 0.3, 0.4], [0.5, 0.5, 0.5, 0.5]]

        health = await emb.health_check()
        assert health.status == "ok"


@pytest.mark.asyncio
async def test_embedding_client_rejects_wrong_dimension() -> None:
    settings = Settings(_env_file=None, embedding_dim=1024)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, base_url="http://emb.local") as http_client:
        emb = EmbeddingClient(settings, http_client=http_client)
        with pytest.raises(ValueError, match="dimension mismatch"):
            await emb.embed_one("hello")


@pytest.mark.asyncio
async def test_llm_client_unconfigured_graceful() -> None:
    settings = Settings(_env_file=None, llm_api_key="")
    llm = LLMClient(settings)
    status = await llm.health_check()
    assert status.status == "not_configured"
    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        _ = llm.client


@pytest.mark.asyncio
async def test_llm_client_models_404_tolerated_but_401_errors() -> None:
    from unittest.mock import AsyncMock, MagicMock

    import openai

    settings = Settings(_env_file=None, llm_api_key="sk-test")

    mock_404_client = MagicMock()
    req = httpx.Request("GET", "https://api.example.com/v1/models")
    resp_404 = httpx.Response(404, request=req)
    mock_404_client.models.list = AsyncMock(
        side_effect=openai.NotFoundError("not found", response=resp_404, body=None)
    )
    llm_404 = LLMClient(settings, client=mock_404_client)
    st_404 = await llm_404.health_check()
    assert st_404.status == "ok"
    assert st_404.meta["probe"] == "models_endpoint_unsupported"

    mock_401_client = MagicMock()
    resp_401 = httpx.Response(401, request=req)
    mock_401_client.models.list = AsyncMock(
        side_effect=openai.AuthenticationError("bad key", response=resp_401, body=None)
    )
    llm_401 = LLMClient(settings, client=mock_401_client)
    st_401 = await llm_401.health_check()
    assert st_401.status == "error"


@pytest.mark.asyncio
async def test_langfuse_tracker_disabled_and_enabled_health() -> None:
    disabled_settings = Settings(_env_file=None, langfuse_enabled=False)
    tracker = LangfuseTracker(disabled_settings)
    trace_id = tracker.record_trace(name="test", input_data="hi", output_data="ok")
    assert len(trace_id) == 32
    assert (await tracker.health_check()).status == "not_configured"

    enabled_settings = Settings(
        _env_file=None,
        langfuse_enabled=True,
        langfuse_host="http://lf.local",
        langfuse_public_key="pk-1",
        langfuse_secret_key="sk-1",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/public/health":
            return httpx.Response(200, json={"status": "OK"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        enabled_tracker = LangfuseTracker(enabled_settings, http_client=http_client)
        assert (await enabled_tracker.health_check()).status == "ok"
