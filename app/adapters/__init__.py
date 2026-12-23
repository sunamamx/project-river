"""Unified platform adapters for Kuaishou and Douyin webhooks."""

from app.adapters.base import InboundMessage, OutboundReply, PlatformAdapter
from app.adapters.douyin import DouyinAdapter
from app.adapters.kuaishou import KuaishouAdapter
from app.core.config import Settings


def get_adapter(platform: str, settings: Settings) -> PlatformAdapter:
    """Return the platform adapter instance for 'kuaishou' or 'douyin'."""
    normalized = platform.strip().lower()
    if normalized == "kuaishou":
        return KuaishouAdapter(settings)
    if normalized == "douyin":
        return DouyinAdapter(settings)
    raise ValueError(f"Unsupported platform: {platform!r}")


__all__ = [
    "DouyinAdapter",
    "InboundMessage",
    "KuaishouAdapter",
    "OutboundReply",
    "PlatformAdapter",
    "get_adapter",
]
