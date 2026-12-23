"""Shared pytest fixtures for offline unit tests."""

from unittest.mock import AsyncMock

import pytest

from app.core.config import Settings
from app.core.container import AppContainer
from app.core.schemas import DependencyStatus


@pytest.fixture
def test_settings() -> Settings:
    """Isolated Settings that do not read a local .env file."""
    return Settings(
        _env_file=None,
        app_name="ecom-copilot-test",
        app_env="test",
        llm_api_key="",
        langfuse_enabled=False,
    )


def make_mock_container(
    settings: Settings | None = None,
    overrides: dict[str, DependencyStatus] | None = None,
) -> AppContainer:
    """Create an AppContainer whose 6 clients are AsyncMocks."""
    resolved_settings = settings or Settings(
        _env_file=None,
        app_name="ecom-copilot-test",
        app_env="test",
        llm_api_key="",
        langfuse_enabled=False,
    )
    defaults = {
        "postgres": DependencyStatus(status="ok", latency_ms=1.2),
        "redis": DependencyStatus(status="ok", latency_ms=0.8),
        "milvus": DependencyStatus(status="ok", latency_ms=3.5),
        "embedding": DependencyStatus(status="ok", latency_ms=4.1),
        "llm": DependencyStatus(status="not_configured", latency_ms=0.0, detail="empty key"),
        "langfuse": DependencyStatus(status="not_configured", latency_ms=0.0, detail="disabled"),
    }
    if overrides:
        defaults.update(overrides)

    mocks = {}
    for name, dep_status in defaults.items():
        m = AsyncMock()
        m.health_check = AsyncMock(return_value=dep_status)
        m.close = AsyncMock(return_value=None)
        mocks[name] = m

    return AppContainer(
        settings=resolved_settings,
        postgres=mocks["postgres"],
        redis=mocks["redis"],
        milvus=mocks["milvus"],
        embedding=mocks["embedding"],
        llm=mocks["llm"],
        langfuse=mocks["langfuse"],
    )
