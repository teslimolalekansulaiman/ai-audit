"""Application settings, read from the environment (or a local .env file)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="", extra="ignore")

    # psycopg3 serves both the async app engine and Alembic's sync engine.
    database_url: str = "postgresql+psycopg://audit:audit@localhost:5432/audit"

    api_prefix: str = "/api"

    # Vite dev server origins; override in deployment.
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # Echo SQL to the log. Useful while developing migrations.
    sql_echo: bool = False

    @property
    def sync_database_url(self) -> str:
        """Alembic and the seed script run synchronously against the same database."""
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
