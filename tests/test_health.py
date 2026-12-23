"""Unit tests for /health and /health/deps endpoints."""

import httpx
import pytest

from app.core.config import Settings
from app.core.schemas import DependencyStatus
from app.main import create_app
from tests.conftest import make_mock_container


@pytest.mark.asyncio
async def test_liveness_health(test_settings: Settings) -> None:
    container = make_mock_container(test_settings)
    app = create_app(settings=test_settings, container=container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["app"] == "ecom-copilot-test"
    assert body["env"] == "test"


@pytest.mark.asyncio
async def test_health_deps_ok_with_optional_not_configured(test_settings: Settings) -> None:
    container = make_mock_container(test_settings)
    app = create_app(settings=test_settings, container=container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health/deps")

    assert resp.status_code == 200
    body = resp.json()
    assert body["overall_status"] == "ok"
    assert set(body["dependencies"].keys()) == {
        "postgres",
        "redis",
        "milvus",
        "embedding",
        "llm",
        "langfuse",
    }
    assert body["dependencies"]["llm"]["status"] == "not_configured"


@pytest.mark.asyncio
async def test_health_deps_degraded_and_strict_503(test_settings: Settings) -> None:
    container = make_mock_container(
        test_settings,
        overrides={
            "milvus": DependencyStatus(status="error", latency_ms=12.0, detail="Connection refused")
        },
    )
    app = create_app(settings=test_settings, container=container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp_default = await client.get("/health/deps")
        resp_strict = await client.get("/health/deps?strict=true")

    assert resp_default.status_code == 200
    assert resp_default.json()["overall_status"] == "degraded"
    assert resp_strict.status_code == 503
    assert resp_strict.json()["dependencies"]["milvus"]["status"] == "error"
