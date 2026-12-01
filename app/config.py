"""Application configuration loaded from environment variables."""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the price monitor backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str = (
        "postgresql+psycopg://postgres:postgres@db:5432/price_monitor"
    )
    CHECK_INTERVAL_MINUTES: int = 30
    REQUEST_TIMEOUT: int = 15
    ALERT_COOLDOWN_MINUTES: int = 60

    # Email (SMTP STARTTLS)
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM: str | None = None
    SMTP_TO: str | None = None

    # Discord Webhook
    DISCORD_WEBHOOK_URL: str | None = None

    # Telegram Bot API
    TELEGRAM_BOT_TOKEN: str | None = None
    TELEGRAM_CHAT_ID: str | None = None

    # HTTP scraper client
    USER_AGENT: str = (
        "Mozilla/5.0 (compatible; PriceMonitorBot/1.0; "
        "+https://github.com/price-monitor)"
    )

    LOG_LEVEL: str = "INFO"

    @field_validator(
        "SMTP_HOST",
        "SMTP_USER",
        "SMTP_PASSWORD",
        "SMTP_FROM",
        "SMTP_TO",
        "DISCORD_WEBHOOK_URL",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        mode="before",
    )
    @classmethod
    def _blank_str_to_none(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


settings = get_settings()
