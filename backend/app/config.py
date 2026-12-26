"""Centralized application configuration loaded from environment variables."""

from functools import lru_cache
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed configuration settings for TrustTrace."""

    APP_NAME: str = "TrustTrace"
    APP_VERSION: str = "0.1.0"
    APP_ENV: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str = "sqlite:///./trusttrace.db"
    MAX_UPLOAD_SIZE_MB: int = 10
    UPLOAD_DIR: str = "uploads"
    API_V1_PREFIX: str = "/api/v1"

    FETCH_TIMEOUT_SECONDS: float = 10.0
    FETCH_MAX_REDIRECTS: int = 5
    FETCH_MAX_BYTES: int = 2 * 1024 * 1024
    USER_AGENT: str = "TrustTraceBot/0.1 (+https://github.com/trusttrace)"

    PDF_MAX_PAGES: int = 25
    IMAGE_MAX_PIXELS: int = 25_000_000
    OCR_TIMEOUT_SECONDS: int = 20
    TESSERACT_CMD: str | None = None

    # M12 Live Evidence Discovery (API keys stored as SecretStr so they are masked everywhere)
    SEARCH_PROVIDER: str = "unconfigured"
    BRAVE_SEARCH_API_KEY: SecretStr | None = None
    BRAVE_SEARCH_TIMEOUT_SECONDS: float = 10.0
    TAVILY_API_KEY: SecretStr | None = None
    TAVILY_SEARCH_TIMEOUT_SECONDS: float = 10.0
    DISCOVERY_MAX_QUERIES: int = 5
    DISCOVERY_MAX_RESULTS_PER_QUERY: int = 5
    DISCOVERY_MAX_PAGES_TO_FETCH: int = 4
    DISCOVERY_FETCH_PAGES: bool = True
    EVIDENCE_STALE_DAYS: int = 365

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()


settings = get_settings()
