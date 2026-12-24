"""Unit tests for public demo write-protection (X-API-Key) and Redis IP rate limiting."""

from types import SimpleNamespace

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api.agent import router as agent_router
from app.api.cs import router as cs_router
from app.api.ingest import router as ingest_router
from app.api.kb import router as kb_router
from app.api.ops import router as ops_router
from app.api.tickets import router as tickets_router
from app.api.webhooks import router as webhooks_router
from app.core.config import Settings
from app.core.security import enforce_public_llm_rate_limit, require_write_api_key


class FakeRedisCounter:
    """In-memory Redis stub supporting incr_with_ttl."""

    def __init__(self, fail: bool = False) -> None:
        self.counts: dict[str, int] = {}
        self.fail = fail

    async def incr_with_ttl(self, *key_parts: str, ttl_seconds: int = 60) -> int:
        if self.fail:
            raise RuntimeError("redis connection refused")
        key = ":".join(key_parts)
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]


def _build_guard_app(
    *,
    write_key: str = "",
    per_min: int = 2,
    per_day: int = 5,
    redis_fail: bool = False,
) -> tuple[FastAPI, FakeRedisCounter]:
    app = FastAPI()
    settings = Settings(
        demo_write_api_key=write_key,
        public_llm_rate_limit_per_min=per_min,
        public_llm_rate_limit_per_day=per_day,
    )
    fake_redis = FakeRedisCounter(fail=redis_fail)
    app.state.container = SimpleNamespace(settings=settings, redis=fake_redis)

    @app.post("/test-write", dependencies=[Depends(require_write_api_key)])
    async def test_write() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/test-llm", dependencies=[Depends(enforce_public_llm_rate_limit)])
    async def test_llm() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(ingest_router)
    app.include_router(kb_router)
    app.include_router(tickets_router)
    app.include_router(ops_router)
    app.include_router(cs_router)
    app.include_router(agent_router)
    app.include_router(webhooks_router)
    return app, fake_redis


def test_write_guard_passthrough_when_key_empty() -> None:
    app, _ = _build_guard_app(write_key="")
    client = TestClient(app)
    resp = client.post("/test-write")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_write_guard_blocks_missing_and_wrong_key() -> None:
    app, _ = _build_guard_app(write_key="super-secret-demo-key")
    client = TestClient(app)

    assert client.post("/test-write").status_code == 401
    assert client.post("/test-write", headers={"X-API-Key": "wrong"}).status_code == 401

    ok = client.post("/test-write", headers={"X-API-Key": "super-secret-demo-key"})
    assert ok.status_code == 200


def test_real_mutating_routes_reject_unauthorized_requests() -> None:
    app, _ = _build_guard_app(write_key="prod-demo-key")
    client = TestClient(app)

    assert client.post("/api/v1/ingest/sync-failed").status_code == 401
    assert client.delete("/api/v1/kb/doc_test_1").status_code == 401
    assert (
        client.post(
            "/api/v1/tickets/tk_001/resolve",
            json={"human_reply": "ok", "status": "resolved"},
        ).status_code
        == 401
    )
    assert client.post("/api/v1/ops/daily-digest", json={}).status_code == 401
    assert client.post("/api/v1/ops/promote-qa", json={}).status_code == 401


def test_public_llm_rate_limit_enforced_by_ip_and_cf_header() -> None:
    app, fake_redis = _build_guard_app(write_key="admin-key", per_min=2, per_day=5)
    client = TestClient(app)
    headers = {"CF-Connecting-IP": "203.0.113.10"}

    assert client.post("/test-llm", headers=headers).status_code == 200
    assert client.post("/test-llm", headers=headers).status_code == 200
    third = client.post("/test-llm", headers=headers)
    assert third.status_code == 429
    assert "每分钟最多 2 次" in third.json()["detail"]

    # Another IP via X-Forwarded-For is tracked independently
    other = client.post("/test-llm", headers={"X-Forwarded-For": "198.51.100.2, 10.0.0.1"})
    assert other.status_code == 200
    assert "rl:ip:min:203.0.113.10" in fake_redis.counts
    assert "rl:ip:min:198.51.100.2" in fake_redis.counts


def test_public_llm_rate_limit_daily_cap_and_admin_bypass() -> None:
    app, _ = _build_guard_app(write_key="admin-key", per_min=10, per_day=2)
    client = TestClient(app)
    ip_headers = {"CF-Connecting-IP": "203.0.113.22"}

    assert client.post("/test-llm", headers=ip_headers).status_code == 200
    assert client.post("/test-llm", headers=ip_headers).status_code == 200
    blocked = client.post("/test-llm", headers=ip_headers)
    assert blocked.status_code == 429
    assert "每日最多 2 次" in blocked.json()["detail"]

    # Valid admin X-API-Key bypasses IP rate limit
    admin_resp = client.post(
        "/test-llm",
        headers={**ip_headers, "X-API-Key": "admin-key"},
    )
    assert admin_resp.status_code == 200


def test_public_llm_rate_limit_graceful_fallback_when_redis_down() -> None:
    app, _ = _build_guard_app(write_key="admin-key", per_min=1, per_day=1, redis_fail=True)
    client = TestClient(app)
    assert client.post("/test-llm").status_code == 200
    assert client.post("/test-llm").status_code == 200


def test_cs_and_agent_routes_enforce_rate_limit() -> None:
    app, fake_redis = _build_guard_app(write_key="admin-key", per_min=1, per_day=10)
    # Pre-exhaust the per-minute counter for this IP
    fake_redis.counts["rl:ip:min:203.0.113.99"] = 1
    client = TestClient(app)
    headers = {"CF-Connecting-IP": "203.0.113.99"}

    cs_resp = client.post(
        "/api/v1/cs/chat",
        headers=headers,
        json={"shop_id": "ks_apparel_01", "buyer_id": "b1", "content": "hi"},
    )
    assert cs_resp.status_code == 429

    agent_resp = client.post(
        "/api/v1/agent/chat",
        headers=headers,
        json={"message": "看一下最近7天经营指标"},
    )
    assert agent_resp.status_code == 429

    ks_resp = client.post(
        "/api/v1/webhooks/kuaishou",
        headers=headers,
        json={"shop_id": "ks_apparel_01", "buyer_id": "b1", "content": "hi"},
    )
    assert ks_resp.status_code == 429

    dy_resp = client.post(
        "/api/v1/webhooks/douyin",
        headers=headers,
        json={"shop_id": "dy_beauty_01", "buyer_id": "b2", "content": "hi"},
    )
    assert dy_resp.status_code == 429
