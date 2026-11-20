from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    app_secret_key: str = "dev-only-insecure-key-change-me"  # used to derive the Fernet key

    database_url: str = "postgresql+asyncpg://sw:sw@appdb:5432/sw_app"
    redis_url: str = "redis://redis:6379/0"

    #: Used only by the API's CORS middleware — read here too (rather than kept
    #: API-local) so every process shares one Settings model and one .env.
    cors_allow_origins: list[str] = ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
