"""Fault-tolerant Langfuse v3 observability client."""

import logging
import time
import uuid
from typing import Any

import httpx

from app.core.config import Settings
from app.core.schemas import DependencyStatus

logger = logging.getLogger(__name__)


class LangfuseTracker:
    """Optional Langfuse tracer that degrades gracefully to no-op when disabled."""

    def __init__(self, settings: Settings, http_client: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self._owns_http = http_client is None
        self._http = http_client
        self._sdk: Any | None = None
        self._sdk_init_attempted = False

    @property
    def enabled(self) -> bool:
        return self._settings.langfuse_configured

    def _get_sdk(self) -> Any | None:
        if not self.enabled:
            return None
        if not self._sdk_init_attempted:
            self._sdk_init_attempted = True
            try:
                from langfuse import Langfuse

                self._sdk = Langfuse(
                    public_key=self._settings.langfuse_public_key,
                    secret_key=self._settings.langfuse_secret_key,
                    host=self._settings.langfuse_host,
                )
            except Exception as exc:
                logger.warning("Langfuse SDK unavailable, falling back to no-op: %s", exc)
                self._sdk = None
        return self._sdk

    def record_trace(
        self,
        *,
        name: str,
        input_data: Any,
        output_data: Any,
        metadata: dict[str, Any] | None = None,
        tags: list[str] | None = None,
    ) -> str:
        """Record a trace when enabled and return a trace_id (always non-empty)."""
        trace_id = uuid.uuid4().hex
        sdk = self._get_sdk()
        if sdk is None:
            return trace_id
        try:
            sdk.trace(
                id=trace_id,
                name=name,
                input=input_data,
                output=output_data,
                metadata=metadata or {},
                tags=tags or [],
            )
        except Exception as exc:
            logger.warning("Failed to send Langfuse trace %s: %s", trace_id, exc)
        return trace_id

    async def health_check(self) -> DependencyStatus:
        if not self.enabled:
            return DependencyStatus(
                status="not_configured",
                latency_ms=0.0,
                detail="LANGFUSE_ENABLED is false or keys are empty",
                meta={"host": self._settings.langfuse_host},
            )
        start = time.perf_counter()
        try:
            if self._http is None:
                self._http = httpx.AsyncClient(timeout=5.0)
            url = f"{self._settings.langfuse_host.rstrip('/')}/api/public/health"
            resp = await self._http.get(url)
            resp.raise_for_status()
            latency = round((time.perf_counter() - start) * 1000, 2)
            sdk_ready = self._get_sdk() is not None
            return DependencyStatus(
                status="ok",
                latency_ms=latency,
                detail=None if sdk_ready else "Langfuse server reachable, but SDK unavailable",
                meta={"host": self._settings.langfuse_host, "sdk_ready": sdk_ready},
            )
        except Exception as exc:
            latency = round((time.perf_counter() - start) * 1000, 2)
            return DependencyStatus(
                status="error",
                latency_ms=latency,
                detail=f"{type(exc).__name__}: {exc}",
                meta={"host": self._settings.langfuse_host},
            )

    async def close(self) -> None:
        if self._sdk is not None:
            try:
                self._sdk.flush()
            except Exception:
                pass
            self._sdk = None
        if self._owns_http and self._http is not None:
            await self._http.aclose()
            self._http = None
