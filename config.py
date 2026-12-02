"""Runtime settings.

Each value comes from the process environment first, then from the `.env` file next to this module.
Only the variable names are documented anywhere; the values stay in `.env` on the server and never
reach the browser, a log line or an API response.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional

ENV_FILE = Path(__file__).resolve().parent / ".env"


class ConfigError(RuntimeError):
    """A required setting is missing. The message names the variable, never a value."""


@dataclass(frozen=True)
class Settings:
    supabase_url: str = ""
    supabase_key: str = field(default="", repr=False)
    bookings_table: str = "cancelled_booking"
    flights_table: str = "open_booking"
    confirmations_table: str = "rebooking_confirmation"
    openrouter_api_key: str = field(default="", repr=False)
    openrouter_model: str = ""
    openrouter_timeout: float = 15.0
    port: int = 8000

    @property
    def model_configured(self) -> bool:
        return bool(self.openrouter_api_key and self.openrouter_model)

    def require_supabase(self) -> None:
        if not self.supabase_url or not self.supabase_key:
            raise ConfigError("SUPABASE_URL and SUPABASE_KEY are required (set them in .env)")


def read_env_file(path: Path = ENV_FILE) -> dict[str, str]:
    """KEY=value lines (KEY: value is also accepted); blank lines and # comments are ignored;
    surrounding quotes are removed. A name that appears twice keeps its last value."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        separator = "=" if "=" in line else ":"
        if not line or line.startswith("#") or separator not in line:
            continue
        name, value = line.split(separator, 1)
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def load_settings(env_file: Path = ENV_FILE, environ: Optional[Mapping[str, str]] = None) -> Settings:
    file_values = read_env_file(env_file)
    environ = os.environ if environ is None else environ

    def get(name: str) -> str:
        return (environ.get(name) or file_values.get(name) or "").strip()

    defaults = Settings()
    return Settings(
        supabase_url=get("SUPABASE_URL"),
        # SUPABASE_ANON_KEY is an older name for the same setting, still read for existing .env files.
        supabase_key=get("SUPABASE_KEY") or get("SUPABASE_ANON_KEY"),
        bookings_table=get("CANCELLED_BOOKINGS_TABLE") or defaults.bookings_table,
        flights_table=get("OPEN_SEATS_TABLE") or defaults.flights_table,
        confirmations_table=get("CONFIRMATIONS_TABLE") or defaults.confirmations_table,
        openrouter_api_key=get("OPENROUTER_API_KEY"),
        openrouter_model=get("OPENROUTER_MODEL"),
        openrouter_timeout=_positive(get("OPENROUTER_TIMEOUT"), float, defaults.openrouter_timeout),
        port=_positive(get("PORT"), int, defaults.port),
    )


def _positive(text: str, kind, default):
    try:
        value = kind(text)
    except ValueError:
        return default
    return value if value > 0 else default
