"""Async PostgreSQL 16 client built on SQLAlchemy + asyncpg."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings
from app.core.schemas import DependencyStatus


class PostgresClient:
    """Manages the async SQLAlchemy engine and session factory."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    @property
    def engine(self) -> AsyncEngine:
        if self._engine is None:
            self._engine = create_async_engine(
                self._settings.database_url,
                pool_size=self._settings.db_pool_size,
                max_overflow=self._settings.db_max_overflow,
                pool_pre_ping=True,
                pool_recycle=1800,
                connect_args={"timeout": 5.0},
                echo=False,
            )
            self._session_factory = async_sessionmaker(
                bind=self._engine,
                class_=AsyncSession,
                expire_on_commit=False,
            )
        return self._engine

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        _ = self.engine
        assert self._session_factory is not None
        return self._session_factory

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.session_factory() as sess:
            yield sess

    async def health_check(self, timeout: float = 5.0) -> DependencyStatus:
        start = time.perf_counter()
        try:
            async def _ping() -> int:
                async with self.engine.connect() as conn:
                    res = await conn.execute(text("SELECT 1"))
                    return int(res.scalar_one())

            val = await asyncio.wait_for(_ping(), timeout=timeout)
            latency = round((time.perf_counter() - start) * 1000, 2)
            return DependencyStatus(
                status="ok" if val == 1 else "error",
                latency_ms=latency,
                meta={
                    "pool_size": self._settings.db_pool_size,
                    "max_overflow": self._settings.db_max_overflow,
                },
            )
        except Exception as exc:
            latency = round((time.perf_counter() - start) * 1000, 2)
            return DependencyStatus(
                status="error",
                latency_ms=latency,
                detail=f"{type(exc).__name__}: {exc}",
            )

    async def close(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None
