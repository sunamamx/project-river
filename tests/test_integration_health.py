"""Live integration tests against production infrastructure (192.168.31.174).

Skipped by default (`pytest`). Run explicitly with:
    pytest -m integration -v
"""

import pytest

from app.core.config import Settings
from app.core.container import AppContainer
from app.services.kb.sync import KBSyncService


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_infra_health_probe() -> None:
    """Verify real connectivity to configured PG / Redis / Milvus / bge-m3 services."""
    settings = Settings()
    container = AppContainer.from_settings(settings)
    try:
        deps = await container.check_dependencies()
        for name in ("postgres", "redis", "milvus", "embedding"):
            assert deps[name].status == "ok", f"{name} failed: {deps[name].detail}"
    finally:
        await container.close()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_kb_search_returns_relevant_product_and_global_policy() -> None:
    """Verify live bge-m3 + Milvus retrieval on seeded 6-shop knowledge base."""
    settings = Settings()
    container = AppContainer.from_settings(settings)
    try:
        kb = KBSyncService(container)

        size_res = await kb.search(
            query="重磅380g连帽卫衣 175cm 140斤穿什么码",
            shop_id="ks_apparel_01",
            top_k=3,
            include_qa_memory=False,
        )
        assert size_res["kb_hits"], "Expected non-empty KB hits for product size query"
        assert size_res["kb_hits"][0]["doc_id"] == "prod_KS-M-001"
        assert size_res["kb_top_score"] >= 0.55

        policy_res = await kb.search(
            query="买回来不合适支持7天无理由退货吗有运费险吗",
            shop_id="dy_general_01",
            top_k=3,
            include_qa_memory=False,
        )
        assert policy_res["kb_hits"], "Expected GLOBAL policy hit for any shop"
        assert any(h["shop_id"] == "GLOBAL" for h in policy_res["kb_hits"])
        assert policy_res["kb_top_score"] >= 0.55
    finally:
        await container.close()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_llm_chat_json_smoke() -> None:
    """Verify real LLM connectivity and structured JSON response when LLM_API_KEY is set."""
    settings = Settings()
    if not settings.llm_configured:
        pytest.skip("LLM_API_KEY not configured")
    container = AppContainer.from_settings(settings)
    try:
        health = await container.llm.health_check()
        assert health.status == "ok", f"LLM health check failed: {health.detail}"

        result = await container.llm.chat_json(
            [
                {
                    "role": "system",
                    "content": '仅返回合法 JSON：{"ok": true, "reply": "简短中文问候"}',
                },
                {"role": "user", "content": "你好，测试连通性"},
            ]
        )
        assert result.get("ok") is True
        assert isinstance(result.get("reply"), str) and result["reply"].strip()
        assert "<think>" not in result["reply"]
    finally:
        await container.close()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_langfuse_auth_and_trace_smoke() -> None:
    """Verify real Langfuse v3 connectivity, project key auth, and trace flush."""
    settings = Settings()
    if not settings.langfuse_configured:
        pytest.skip("LANGFUSE_ENABLED is false or keys are empty")
    container = AppContainer.from_settings(settings)
    try:
        health = await container.langfuse.health_check()
        assert health.status == "ok", f"Langfuse health check failed: {health.detail}"
        assert health.meta.get("sdk_ready") is True

        sdk = container.langfuse._get_sdk()
        assert sdk is not None
        assert sdk.auth_check() is True, "Langfuse auth_check failed: verify public/secret keys"

        trace_id = container.langfuse.record_trace(
            name="integration_smoke",
            input_data={"check": "langfuse_connectivity"},
            output_data={"status": "ok"},
            metadata={"env": settings.app_env, "service": settings.app_name},
            tags=["smoke", "integration"],
        )
        assert trace_id
    finally:
        await container.close()
