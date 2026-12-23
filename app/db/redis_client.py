"""Async Redis 7 client with enforced key namespace prefix (ecom:*)."""

import time
from typing import Any

import redis.asyncio as aioredis

from app.core.config import Settings
from app.core.schemas import DependencyStatus


class RedisClient:
    """Thin wrapper around redis.asyncio enforcing the configured key prefix."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: aioredis.Redis | None = None

    @property
    def client(self) -> aioredis.Redis:
        if self._client is None:
            self._client = aioredis.from_url(
                self._settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=5.0,
                socket_timeout=5.0,
            )
        return self._client

    def key(self, *parts: str) -> str:
        """Return a namespaced Redis key, e.g. ecom:idem:kuaishou:123."""
        return self._settings.redis_key(*parts)

    async def set_if_absent(
        self,
        *key_parts: str,
        value: str = "1",
        ttl_seconds: int = 86400,
    ) -> bool:
        """Atomic SET NX EX helper for idempotency and distributed locks."""
        result = await self.client.set(self.key(*key_parts), value, ex=ttl_seconds, nx=True)
        return bool(result)

    async def get_value(self, *key_parts: str) -> Any:
        return await self.client.get(self.key(*key_parts))

    async def set_value(self, *key_parts: str, value: str, ttl_seconds: int | None = None) -> None:
        await self.client.set(self.key(*key_parts), value, ex=ttl_seconds)

    async def delete_key(self, *key_parts: str) -> int:
        return int(await self.client.delete(self.key(*key_parts)))

    async def release_lock(self, *key_parts: str, token: str) -> bool:
        """Atomically release a distributed lock only if the stored value matches token."""
        lua_script = (
            "if redis.call('GET', KEYS[1]) == ARGV[1] then "
            "return redis.call('DEL', KEYS[1]) else return 0 end"
        )
        result = await self.client.eval(lua_script, 1, self.key(*key_parts), token)
        return bool(result)

    async def incr_with_ttl(self, *key_parts: str, ttl_seconds: int = 60) -> int:
        """Atomically increment a counter and set TTL on first increment (for rate limiting)."""
        lua_script = (
            "local c = redis.call('INCR', KEYS[1]) "
            "if c == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end "
            "return c"
        )
        result = await self.client.eval(lua_script, 1, self.key(*key_parts), str(ttl_seconds))
        return int(result)

    async def health_check(self) -> DependencyStatus:
        start = time.perf_counter()
        try:
            pong = await self.client.ping()
            latency = round((time.perf_counter() - start) * 1000, 2)
            return DependencyStatus(
                status="ok" if pong else "error",
                latency_ms=latency,
                meta={"key_prefix": self._settings.redis_key_prefix},
            )
        except Exception as exc:
            latency = round((time.perf_counter() - start) * 1000, 2)
            return DependencyStatus(
                status="error",
                latency_ms=latency,
                detail=f"{type(exc).__name__}: {exc}",
            )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
