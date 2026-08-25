"""Application settings, read from the environment (or a local .env file)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent
# Anchored to this file, so the API, Alembic and the seed script read the same
# settings whichever directory they are launched from. Later files win.
_ENV_FILES = (_BACKEND_DIR.parent / ".env", _BACKEND_DIR / ".env", Path(".env"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILES, env_prefix="", extra="ignore")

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

    # Ingests the bundled illustrative passages at startup so the regulatory tab
    # has something to retrieve. Turn this off once a real corpus loader exists:
    # the tab states plainly that nothing is loaded rather than inventing law.
    load_demo_regulatory_corpus: bool = True

    @property
    def sync_database_url(self) -> str:
        """Alembic and the seed script run synchronously against the same database."""
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
