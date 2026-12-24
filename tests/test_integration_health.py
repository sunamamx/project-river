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


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_company_kb_layered_isolation() -> None:
    """Verify INTERNAL docs are searchable in INTERNAL scope and isolated from buyer shops."""
    settings = Settings()
    container = AppContainer.from_settings(settings)
    try:
        kb = KBSyncService(container)

        # 1. INTERNAL scope retrieves policies, campaigns, and staff directory
        finance_res = await kb.search(
            query="东阳渠锦贸易报销什么时候打款？1万元以上审批谁签字？",
            shop_id="INTERNAL",
            top_k=3,
            include_global=True,
            include_qa_memory=False,
        )
        assert finance_res["kb_hits"]
        assert any(
            h["doc_type"] == "company_policy" and h["shop_id"] == "INTERNAL"
            for h in finance_res["kb_hits"]
        )

        staff_res = await kb.search(
            query="谁负责快手店铺运营？客服主管是谁？",
            shop_id="INTERNAL",
            top_k=3,
            include_global=True,
            include_qa_memory=False,
        )
        assert staff_res["kb_hits"]
        assert any(
            h["doc_type"] == "staff_directory" and h["shop_id"] == "INTERNAL"
            for h in staff_res["kb_hits"]
        )

        # 2. Buyer-facing shop scope retrieves GLOBAL company profile, never INTERNAL docs
        buyer_res = await kb.search(
            query="东阳渠锦贸易有限公司是哪里的公司？有哪些店铺？",
            shop_id="ks_apparel_01",
            top_k=5,
            include_global=True,
            include_qa_memory=False,
        )
        assert buyer_res["kb_hits"]
        assert any(
            h["doc_type"] == "company_profile" and h["shop_id"] == "GLOBAL"
            for h in buyer_res["kb_hits"]
        )
        assert all(h["shop_id"] != "INTERNAL" for h in buyer_res["kb_hits"])

        leak_probe = await kb.search(
            query="林致远 宋丽华 报销审批 员工工号通讯录",
            shop_id="ks_apparel_01",
            top_k=5,
            include_global=True,
            include_qa_memory=False,
        )
        assert all(h["shop_id"] != "INTERNAL" for h in leak_probe["kb_hits"])
    finally:
        await container.close()
