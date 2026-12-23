"""Offline FastAPI TestClient tests for webhooks, CS chat, conversations, and tickets APIs."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.db.models import Base, Shop
from app.main import create_app
from tests.conftest import make_mock_container


class _InMemoryPostgres:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = session_factory

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self._factory() as s:
            yield s

    async def close(self) -> None:
        return None


async def _init_sqlite_db():
    sql_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with sql_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(sql_engine, expire_on_commit=False)
    async with factory() as s:
        s.add(
            Shop(
                shop_id="ks_apparel_01",
                name="星辰潮流男装旗舰店",
                platform="kuaishou",
                category="apparel",
            )
        )
        s.add(
            Shop(
                shop_id="dy_apparel_01",
                name="森系休闲服饰专营店",
                platform="douyin",
                category="apparel",
            )
        )
        await s.commit()
    return sql_engine, factory


def test_webhooks_cs_chat_and_ticket_resolution_flow() -> None:
    import asyncio

    sql_engine, factory = asyncio.run(_init_sqlite_db())
    settings = Settings(_env_file=None, platform_sandbox_mode=True)
    container = make_mock_container(settings=settings)
    container.postgres = _InMemoryPostgres(factory)  # type: ignore[assignment]
    container.redis.incr_with_ttl = AsyncMock(return_value=1)
    container.redis.set_if_absent = AsyncMock(return_value=True)
    container.redis.get_value = AsyncMock(return_value=None)
    container.redis.set_value = AsyncMock(return_value=None)
    container.langfuse.record_trace = MagicMock(return_value="trace_api_001")

    app = create_app(settings=settings, container=container)
    try:
        with TestClient(app) as client:
            # 1. Kuaishou webhook -> greeting auto_replied
            r_ks = client.post(
                "/api/v1/webhooks/kuaishou",
                json={
                    "shop_id": "ks_apparel_01",
                    "buyer_id": "b_ks_1",
                    "msg_id": "ks_m_001",
                    "content": "你好",
                },
            )
            assert r_ks.status_code == 200
            assert r_ks.json()["result"] == 1
            assert r_ks.json()["decision"] == "auto_replied"

            # 2. Douyin webhook -> high-risk handoff creates ticket
            r_dy = client.post(
                "/api/v1/webhooks/douyin",
                json={
                    "log_id": "dy_m_001",
                    "msg": {
                        "shop_id": "dy_apparel_01",
                        "pigeon_cid": "b_dy_1",
                        "msg_content": "我要转人工处理问题",
                    },
                },
            )
            assert r_dy.status_code == 200
            dy_body = r_dy.json()
            assert dy_body["code"] == 0
            assert dy_body["data"]["decision"] == "handoff"
            ticket_id = dy_body["data"]["handoff_ticket_id"]
            assert ticket_id is not None

            # 3. Direct CS chat on unknown shop -> 404
            r_404 = client.post(
                "/api/v1/cs/chat",
                json={"shop_id": "unknown_shop", "buyer_id": "b1", "content": "你好"},
            )
            assert r_404.status_code == 404

            # 4. List conversations
            r_convs = client.get("/api/v1/cs/conversations?shop_id=dy_apparel_01")
            assert r_convs.status_code == 200
            assert r_convs.json()["total"] == 1
            assert len(r_convs.json()["items"][0]["messages"]) == 2

            # 5. List open tickets and resolve
            r_tkts = client.get("/api/v1/tickets?status=open")
            assert r_tkts.status_code == 200
            assert r_tkts.json()["total"] == 1
            assert r_tkts.json()["items"][0]["ticket_id"] == ticket_id

            r_res = client.post(
                f"/api/v1/tickets/{ticket_id}/resolve",
                json={"human_reply": "您好，已为您核实并处理完毕。", "status": "resolved"},
            )
            assert r_res.status_code == 200
            assert r_res.json()["ticket"]["status"] == "resolved"
            assert r_res.json()["human_message_recorded"] is True
            # Redis session cache should be invalidated after recording human reply
            container.redis.delete_key.assert_awaited()

            # 5b. Re-resolving an already resolved ticket -> 409 Conflict
            r_res_dup = client.post(
                f"/api/v1/tickets/{ticket_id}/resolve",
                json={"human_reply": "重复提交", "status": "resolved"},
            )
            assert r_res_dup.status_code == 409

            # 6. Resolve non-existent ticket -> 404
            r_tkt_404 = client.post(
                "/api/v1/tickets/tkt_missing/resolve",
                json={"human_reply": "ok"},
            )
            assert r_tkt_404.status_code == 404
    finally:
        asyncio.run(sql_engine.dispose())


def test_webhook_signature_rejected_when_not_sandbox() -> None:
    settings = Settings(
        _env_file=None,
        platform_sandbox_mode=False,
        kuaishou_app_secret="secret_key",
    )
    container = make_mock_container(settings=settings)
    app = create_app(settings=settings, container=container)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/webhooks/kuaishou",
            json={"shop_id": "ks_apparel_01", "buyer_id": "b1", "content": "你好"},
            headers={"X-Kuaishou-Signature": "invalid"},
        )
        assert resp.status_code == 401
