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
