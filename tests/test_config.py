"""Unit tests for application Settings and key helpers."""

from app.core.config import Settings


def test_default_settings_and_thresholds() -> None:
    s = Settings(_env_file=None)
    assert s.app_port == 8100
    assert s.db_pool_size + s.db_max_overflow <= 10
    assert s.cs_kb_threshold == 0.58
    assert s.cs_qa_memory_threshold == 0.78
    assert s.cs_confidence_threshold == 0.75
    assert s.embedding_dim == 1024
    assert s.llm_configured is False
    assert s.langfuse_configured is False


def test_redis_key_namespacing() -> None:
    s = Settings(_env_file=None, redis_key_prefix="ecom")
    assert s.redis_key("idem", "kuaishou", "msg_001") == "ecom:idem:kuaishou:msg_001"
    assert s.redis_key(":sess:", "ks_01", ":buyer_9:") == "ecom:sess:ks_01:buyer_9"


def test_optional_flags_when_configured() -> None:
    s = Settings(
        _env_file=None,
        llm_api_key="sk-test-key",
        langfuse_enabled=True,
        langfuse_public_key="pk-lf-1",
        langfuse_secret_key="sk-lf-1",
    )
    assert s.llm_configured is True
    assert s.langfuse_configured is True
