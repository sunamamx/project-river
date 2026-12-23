"""Initialize PostgreSQL tables (8 core tables) and Milvus collections (idempotent)."""

import asyncio
import logging

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.milvus_client import MilvusStore
from app.db.models import Base
from app.db.postgres import PostgresClient

logger = logging.getLogger(__name__)


async def init_all() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)

    pg = PostgresClient(settings)
    milvus = MilvusStore(settings)
    try:
        logger.info("Creating PostgreSQL tables if not exist...")
        async with pg.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        table_names = sorted(Base.metadata.tables.keys())
        logger.info("PostgreSQL tables ready (%d): %s", len(table_names), ", ".join(table_names))

        logger.info(
            "Ensuring Milvus collections (%s, %s)...",
            settings.milvus_kb_collection,
            settings.milvus_qa_collection,
        )
        created = await milvus.ensure_collections()
        logger.info("Milvus collections ready: %s", created)
    finally:
        await pg.close()
        await milvus.close()


if __name__ == "__main__":
    asyncio.run(init_all())
