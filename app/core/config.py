"""Application settings powered by pydantic-settings."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "ecom-copilot"
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8100, ge=1, le=65535)
    log_level: str = "INFO"

    # PostgreSQL 16 (pool_size + max_overflow <= 10 to respect host max_connections=100)
    database_url: str = "postgresql+asyncpg://ecom_app:CHANGE_ME@192.168.31.174:5432/ecom_copilot"
    db_pool_size: int = Field(default=4, ge=1, le=10)
    db_max_overflow: int = Field(default=6, ge=0, le=10)

    # Redis 7
    redis_url: str = "redis://192.168.31.174:6379/0"
    redis_key_prefix: str = "ecom"

    # Milvus v2.6.7
    milvus_uri: str = "http://192.168.31.174:19530"
    milvus_token: str = ""
    milvus_kb_collection: str = "ecom_kb_chunks"
    milvus_qa_collection: str = "ecom_qa_memory"

    # Local bge-m3 Embedding service (:8083)
    embedding_base_url: str = "http://192.168.31.174:8083"
    embedding_model: str = "bge-m3"
    embedding_dim: int = Field(default=1024, ge=1)
    embedding_timeout_seconds: float = Field(default=15.0, gt=0)

    # Cloud OpenAI-compatible LLM API (e.g. MiniMax CN: https://api.minimax.cn/v1)
    llm_base_url: str = "https://api.minimax.cn/v1"
    llm_api_key: str = ""
    llm_model: str = "MiniMax-M3.1-Flash"
    llm_reasoning_effort: str = "low"
    llm_max_completion_tokens: int | None = Field(default=None, ge=1)
    llm_timeout_seconds: float = Field(default=45.0, gt=0)

    # Langfuse v3
    langfuse_enabled: bool = False
    langfuse_host: str = "http://192.168.31.174:3000"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    # Smart CS anti-hallucination thresholds (DESIGN.md v1.1)
    cs_kb_threshold: float = Field(default=0.58, ge=0.0, le=1.0)
    cs_qa_memory_threshold: float = Field(default=0.78, ge=0.0, le=1.0)
    cs_confidence_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    cs_rate_limit_per_min: int = Field(default=20, ge=1)

    # Platform adapters (sandbox by default)
    platform_sandbox_mode: bool = True
    kuaishou_app_secret: str = ""
    douyin_app_secret: str = ""

    # Public demo security guard & IP rate limit
    demo_write_api_key: str = ""
    public_llm_rate_limit_per_min: int = Field(default=12, ge=1)
    public_llm_rate_limit_per_day: int = Field(default=100, ge=1)

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key.strip() and self.llm_base_url.strip())

    @property
    def langfuse_configured(self) -> bool:
        return bool(
            self.langfuse_enabled
            and self.langfuse_public_key.strip()
            and self.langfuse_secret_key.strip()
            and self.langfuse_host.strip()
        )

    def redis_key(self, *parts: str) -> str:
        """Build a namespaced Redis key with the configured prefix (e.g. ecom:idem:...)."""
        cleaned = [p.strip(":") for p in parts if p and p.strip(":")]
        prefix = self.redis_key_prefix.strip(":")
        return ":".join([prefix, *cleaned]) if prefix else ":".join(cleaned)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
