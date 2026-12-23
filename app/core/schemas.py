"""Shared Pydantic schemas for health checks and common responses."""

from typing import Any, Literal

from pydantic import BaseModel, Field

DepState = Literal["ok", "not_configured", "error"]


class DependencyStatus(BaseModel):
    """Health status of a single external dependency."""

    status: DepState
    latency_ms: float = Field(ge=0.0)
    detail: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    """Lightweight liveness check response."""

    status: Literal["ok"] = "ok"
    app: str
    env: str
    version: str


class DepsHealthResponse(BaseModel):
    """Aggregated dependency readiness check response."""

    overall_status: Literal["ok", "degraded"]
    app: str
    env: str
    version: str
    dependencies: dict[str, DependencyStatus]
