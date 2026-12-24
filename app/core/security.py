"""Public demo write-protection (X-API-Key) and Redis IP rate limiting."""

import hmac
import logging

from fastapi import HTTPException, Request

from app.core.config import Settings
from app.core.container import AppContainer

logger = logging.getLogger(__name__)


def extract_client_ip(request: Request) -> str:
    """Resolve real client IP behind Cloudflare Tunnel or reverse proxies."""
    cf_ip = request.headers.get("CF-Connecting-IP", "").strip()
    if cf_ip:
        return cf_ip

    xff = request.headers.get("X-Forwarded-For", "").strip()
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip

    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def has_valid_write_key(request: Request, settings: Settings) -> bool:
    """Return True when DEMO_WRITE_API_KEY is configured and matches X-API-Key."""
    expected = settings.demo_write_api_key.strip()
    if not expected:
        return False
    provided = request.headers.get("X-API-Key", "").strip()
    if not provided:
        return False
    return hmac.compare_digest(provided, expected)


async def require_write_api_key(request: Request) -> None:
    """FastAPI dependency protecting mutating/admin routes when DEMO_WRITE_API_KEY is set."""
    container: AppContainer | None = getattr(request.app.state, "container", None)
    settings: Settings | None = getattr(container, "settings", None)
    if settings is None:
        return

    expected = settings.demo_write_api_key.strip()
    if not expected:
        return

    provided = request.headers.get("X-API-Key", "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=401,
            detail="需要管理员口令（请在页面顶部输入管理口令，或携带 X-API-Key 请求头）",
        )


async def enforce_public_llm_rate_limit(request: Request) -> None:
    """Per-IP Redis rate limit for public LLM endpoints; valid admin key bypasses."""
    container: AppContainer | None = getattr(request.app.state, "container", None)
    settings: Settings | None = getattr(container, "settings", None)
    redis = getattr(container, "redis", None)
    if settings is None or redis is None:
        return

    if has_valid_write_key(request, settings):
        return

    client_ip = extract_client_ip(request)
    try:
        min_count = await redis.incr_with_ttl(
            "rl", "ip", "min", client_ip, ttl_seconds=60
        )
        if min_count > settings.public_llm_rate_limit_per_min:
            raise HTTPException(
                status_code=429,
                detail=(
                    f"公网演示限流：每分钟最多 {settings.public_llm_rate_limit_per_min} 次对话，"
                    "请稍后再试（管理员可输入口令豁免）"
                ),
            )

        day_count = await redis.incr_with_ttl(
            "rl", "ip", "day", client_ip, ttl_seconds=86400
        )
        if day_count > settings.public_llm_rate_limit_per_day:
            raise HTTPException(
                status_code=429,
                detail=(
                    f"公网演示限流：每日最多 {settings.public_llm_rate_limit_per_day} 次对话，"
                    "请明天再试（管理员可输入口令豁免）"
                ),
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Public LLM rate limit skipped (Redis unavailable): %s", exc)
