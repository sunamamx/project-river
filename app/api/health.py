"""Liveness (/health) and dependency readiness (/health/deps) endpoints."""

from fastapi import APIRouter, Query, Request, Response, status

from app import __version__
from app.core.container import AppContainer
from app.core.schemas import DepsHealthResponse, HealthResponse

router = APIRouter(tags=["health"])


def _get_container(request: Request) -> AppContainer:
    return request.app.state.container


@router.get("/health", response_model=HealthResponse, summary="进程存活检查")
async def health(request: Request) -> HealthResponse:
    container = _get_container(request)
    return HealthResponse(
        app=container.settings.app_name,
        env=container.settings.app_env,
        version=__version__,
    )


@router.get("/health/deps", response_model=DepsHealthResponse, summary="基础设施连通与耗时自检")
async def health_deps(
    request: Request,
    response: Response,
    strict: bool = Query(
        default=False,
        description="为 true 时若任意依赖处于 error 状态则返回 HTTP 503",
    ),
) -> DepsHealthResponse:
    container = _get_container(request)
    deps = await container.check_dependencies()
    has_error = any(dep.status == "error" for dep in deps.values())
    overall = "degraded" if has_error else "ok"
    if strict and has_error:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return DepsHealthResponse(
        overall_status=overall,
        app=container.settings.app_name,
        env=container.settings.app_env,
        version=__version__,
        dependencies=deps,
    )
