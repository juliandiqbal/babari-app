"""Application configuration loaded from backend/.env."""

from __future__ import annotations

import os
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
ENV_PATH = BACKEND_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH)


LOCAL_CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"
MIN_JWT_SECRET_LENGTH = 32
PLACEHOLDER_JWT_SECRET = "change-me-to-a-long-random-string"


def _get_jwt_secret(env: Mapping[str, str], is_production: bool) -> str:
    """Load the JWT secret; only local dev may fall back to a temporary one."""
    val = env.get("JWT_SECRET", "").strip()
    if is_production and (len(val) < MIN_JWT_SECRET_LENGTH or val == PLACEHOLDER_JWT_SECRET):
        raise RuntimeError(
            f"JWT_SECRET wajib diisi dengan teks acak minimal {MIN_JWT_SECRET_LENGTH} "
            "karakter saat APP_ENV=production."
        )
    return val or secrets.token_urlsafe(32)


def _resolve_database_url(raw_url: str) -> str:
    """Resolve relative SQLite paths and point hosted Postgres URLs at psycopg."""
    if raw_url.startswith("sqlite:///./"):
        rel_path = raw_url.removeprefix("sqlite:///./")
        return f"sqlite:///{(BACKEND_DIR / rel_path).resolve()}"
    for scheme in ("postgres://", "postgresql://"):
        if raw_url.startswith(scheme):
            return f"postgresql+psycopg://{raw_url.removeprefix(scheme)}"
    return raw_url


@dataclass(frozen=True)
class Settings:
    """Typed environment settings for the babari backend."""

    is_production: bool
    gemini_api_key: str
    telegram_bot_token: str
    telegram_chat_id: str
    jwt_secret: str
    jwt_algorithm: str
    jwt_expire_minutes: int
    database_url: str
    cors_origins: tuple[str, ...]
    allow_dev_reset_token: bool


def _parse_bool(raw: str, default: bool = False) -> bool:
    val = raw.strip().lower()
    if val in {"1", "true", "yes", "on"}:
        return True
    if val in {"0", "false", "no", "off"}:
        return False
    return default


def load_settings(env: Mapping[str, str]) -> Settings:
    """Build settings from environment variables, failing fast on unsafe production config."""
    is_production = env.get("APP_ENV", "").strip().lower() == "production"
    database_url = env.get("DATABASE_URL", "").strip() or "sqlite:///./babari.db"
    cors_origins = env.get("CORS_ORIGINS", "").strip() or LOCAL_CORS_ORIGINS
    return Settings(
        is_production=is_production,
        gemini_api_key=env.get("GEMINI_API_KEY", "").strip(),
        telegram_bot_token=env.get("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=env.get("TELEGRAM_CHAT_ID", "").strip(),
        jwt_secret=_get_jwt_secret(env, is_production),
        jwt_algorithm="HS256",
        jwt_expire_minutes=60 * 24,
        database_url=_resolve_database_url(database_url),
        cors_origins=tuple(
            origin.strip().rstrip("/") for origin in cors_origins.split(",") if origin.strip()
        ),
        # Showing the code on screen lets anyone take over any account, so it never
        # applies in production no matter what the variable says.
        allow_dev_reset_token=not is_production
        and _parse_bool(env.get("ALLOW_DEV_RESET_TOKEN", "")),
    )


settings = load_settings(os.environ)
