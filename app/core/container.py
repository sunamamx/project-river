"""Centralized dependency container for lifecycle management and test injection."""

import asyncio
from dataclasses import dataclass

from app.core.config import Settings
from app.core.langfuse_client import LangfuseTracker
from app.core.llm import LLMClient
from app.core.schemas import DependencyStatus
from app.db.embedding import EmbeddingClient
from app.db.milvus_client import MilvusStore
from app.db.postgres import PostgresClient
from app.db.redis_client import RedisClient


@dataclass
class AppContainer:
    """Holds all external infrastructure clients for the FastAPI application."""

    settings: Settings
    postgres: PostgresClient
    redis: RedisClient
    milvus: MilvusStore
    embedding: EmbeddingClient
    llm: LLMClient
    langfuse: LangfuseTracker

    @classmethod
    def from_settings(cls, settings: Settings) -> "AppContainer":
        return cls(
            settings=settings,
            postgres=PostgresClient(settings),
            redis=RedisClient(settings),
            milvus=MilvusStore(settings),
            embedding=EmbeddingClient(settings),
            llm=LLMClient(settings),
            langfuse=LangfuseTracker(settings),
        )

    async def check_dependencies(self) -> dict[str, DependencyStatus]:
        """Concurrently probe all 6 infrastructure dependencies."""
        names = ("postgres", "redis", "milvus", "embedding", "llm", "langfuse")
        results = await asyncio.gather(
            self.postgres.health_check(),
            self.redis.health_check(),
            self.milvus.health_check(),
            self.embedding.health_check(),
            self.llm.health_check(),
            self.langfuse.health_check(),
        )
        return dict(zip(names, results, strict=True))

    async def close(self) -> None:
        """Gracefully release all client connections and pools."""
        await asyncio.gather(
            self.postgres.close(),
            self.redis.close(),
            self.milvus.close(),
            self.embedding.close(),
            self.llm.close(),
            self.langfuse.close(),
            return_exceptions=True,
        )
