from __future__ import annotations

from datetime import timezone, tzinfo
from functools import lru_cache
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


SUPPORTED_LANGUAGES = ("uz", "ru", "en")


def normalize_database_url(url: str) -> str:
    """Convert common PostgreSQL URLs to SQLAlchemy asyncpg URLs.

    Render/Heroku style URLs (``postgres://``) and plain ``postgresql://`` URLs are
    converted to ``postgresql+asyncpg://``.  libpq-only query parameters such as
    ``sslmode`` are translated to asyncpg-compatible options.
    """
    url = url.strip()
    if not url:
        return url
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]

    if not url.startswith("postgresql+asyncpg://"):
        return url

    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    sslmode = query.pop("sslmode", None)
    query.pop("channel_binding", None)
    if sslmode and "ssl" not in query:
        if sslmode in {"verify-ca", "verify-full"}:
            query["ssl"] = "verify-full"
        elif sslmode in {"require", "prefer", "allow", "disable"}:
            query["ssl"] = sslmode
    new_query = urlencode(query)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    bot_token: str = ""
    admin_ids: str = ""
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/testbot"
    redis_url: str = ""
    default_language: str = "uz"
    log_level: str = "INFO"
    timezone: str = "Asia/Tashkent"
    throttle_limit: int = 25
    throttle_window: int = 10
    db_echo: bool = False
    expiry_poll_interval: float = 5.0
    auto_create_tables: bool = False

    @property
    def admin_id_set(self) -> set[int]:
        result: set[int] = set()
        for chunk in self.admin_ids.replace(";", ",").split(","):
            chunk = chunk.strip()
            if chunk.isdigit():
                result.add(int(chunk))
        return result

    @property
    def sqlalchemy_url(self) -> str:
        return normalize_database_url(self.database_url)

    @property
    def is_sqlite(self) -> bool:
        return self.sqlalchemy_url.startswith("sqlite")

    @property
    def tz(self) -> tzinfo:
        try:
            return ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            return timezone.utc

    @property
    def default_lang(self) -> str:
        return self.default_language if self.default_language in SUPPORTED_LANGUAGES else "uz"

    @property
    def redis_url_clean(self) -> str | None:
        value = (self.redis_url or "").strip()
        return value or None

    def is_admin(self, telegram_id: int | None) -> bool:
        return bool(telegram_id is not None and telegram_id in self.admin_id_set)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
