"""FastAPI application factory and entrypoint."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.agent import router as agent_router
from app.api.cs import router as cs_router
from app.api.health import router as health_router
from app.api.ingest import router as ingest_router
from app.api.kb import router as kb_router
from app.api.metrics import router as metrics_router
from app.api.ops import router as ops_router
from app.api.tickets import router as tickets_router
from app.api.webhooks import router as webhooks_router
from app.core.config import Settings, get_settings
from app.core.container import AppContainer
from app.core.logging import setup_logging

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    container: AppContainer | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    setup_logging(resolved_settings.log_level)
    resolved_container = container or AppContainer.from_settings(resolved_settings)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Starting %s v%s (env=%s, port=%s)",
            resolved_settings.app_name,
            __version__,
            resolved_settings.app_env,
            resolved_settings.app_port,
        )
        yield
        logger.info("Shutting down %s, closing infrastructure pools...", resolved_settings.app_name)
        await resolved_container.close()

    application = FastAPI(
        title="E-commerce AI Customer Service & Ops Copilot",
        version=__version__,
        lifespan=lifespan,
    )
    application.state.container = resolved_container
    application.include_router(health_router)
    application.include_router(ingest_router)
    application.include_router(kb_router)
    application.include_router(webhooks_router)
    application.include_router(cs_router)
    application.include_router(tickets_router)
    application.include_router(agent_router)
    application.include_router(metrics_router)
    application.include_router(ops_router)

    static_dir = Path(__file__).resolve().parent / "static"
    if static_dir.is_dir():
        application.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

        @application.get("/", include_in_schema=False)
        async def serve_demo_ui() -> FileResponse:
            return FileResponse(static_dir / "index.html")

    return application


app = create_app()
