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

    # Who to record as acting when the platform sent no verified identity.
    #
    # Empty is the correct default and the safe one: a deployment that loses its
    # identity header refuses sign-offs rather than attributing them all to a
    # placeholder. Fill it in on a development machine, where there is no proxy
    # to authenticate anyone and the alternative is not being able to work.
    #
    # It is read *only* when no identity header was present, so setting it in a
    # deployed environment cannot override a real caller - it can only decide
    # what happens to a request that arrived without one.
    dev_actor: str = ""

    # Echo SQL to the log. Useful while developing migrations.
    sql_echo: bool = False

    # The department's service standard for a taxpayer's response, in calendar
    # days from the date an information request was sent: when to draft a first
    # reminder, a second, and when a decision falls due.
    #
    # Configuration rather than constants because they are *our* standard and
    # not a statutory period. Nothing composed from them - no letter, badge or
    # report section - may imply otherwise. Article 64(6)(a) of the VAT
    # Implementing Regulations also says "twenty (20) days" and means the
    # minimum notice the Authority gives before conducting an examination,
    # which is a different thing and not a deadline for producing documents.
    #
    # Calendar days, because the platform holds no KSA holiday calendar and
    # inventing one would be a fabrication. Whatever counts them says so.
    # The ladder, as days:tone:audience steps. The audit team works two gentle
    # reminders a week apart, an escalation at three weeks, then the finance
    # officer and the chief executive five days apart after that.
    #
    # Tones: GENTLE, ESCALATION, EXECUTIVE. Audiences: TAXPAYER, CFO, CEO.
    # A step that cannot be read stops the process from starting rather than
    # being skipped - a ladder missing a rung escalates to the wrong person.
    sla_ladder: str = (
        "7:GENTLE:TAXPAYER,14:GENTLE:TAXPAYER,21:ESCALATION:TAXPAYER,26:EXECUTIVE:CFO,31:EXECUTIVE:CEO"
    )
    #: When the decision falls due, after the last rung. Five days past the
    #: chief executive's letter, matching the rhythm of the two before it.
    sla_decision_days: int = 36

    @property
    def sync_database_url(self) -> str:
        """Alembic and the seed script run synchronously against the same database."""
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
