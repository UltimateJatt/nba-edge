"""Runtime settings. Secrets come only from the environment (or the Windows user environment
when running locally); they are never read from files in the repo."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None and sys.platform == "win32":
        # A variable set with `setx` is only visible to processes started afterwards.
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, _ = winreg.QueryValueEx(key, name)
        except OSError:
            value = None
    return value if value not in (None, "") else default


def _csv(value: str | None, default: list[str]) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()] if value else default


@dataclass(frozen=True)
class Settings:
    bdl_api_key: str | None = field(repr=False)
    database_url: str | None = field(repr=False)
    bdl_base_url: str = "https://api.balldontlie.io"
    # Prop vendors kept in the change log. Game odds keep every vendor (small, useful as consensus).
    prop_vendors: list[str] = field(default_factory=lambda: ["fanduel"])
    # Props are fetched for scheduled games tipping within this many hours.
    props_window_hours: float = 30.0
    archive_raw: bool = True
    code_version: str = "dev"

    odds_key: str | None = field(default=None, repr=False)
    bookmakers: list[str] = field(default_factory=lambda: DEFAULT_BOOKS.copy())
    reserve: int = 500
    maximum: int = 300


DEFAULT_BOOKS = "fanduel draftkings betmgm williamhill_us fanatics espnbet betrivers bovada".split()


def load_settings() -> Settings:
    return Settings(
        odds_key=_env("ODDS_API_KEY"),
        bookmakers=_csv(_env("ODDS_API_BOOKMAKERS"), DEFAULT_BOOKS),
        reserve=int(_env("ODDS_API_RESERVE","1000")),
        maximum=int(_env("ODDS_API_MAX_PER_RUN","300")),
        bdl_api_key=_env("BALLDONTLIE_API_KEY"),
        database_url=_env("DATABASE_URL"),
        prop_vendors=_csv(_env("PROP_VENDORS"), ["fanduel"]),
        props_window_hours=float(_env("PROPS_WINDOW_HOURS", "30")),
        archive_raw=_env("ARCHIVE_RAW", "1") not in ("0", "false", "False"),
        code_version=_env("GITHUB_SHA", _env("CODE_VERSION", "dev")) or "dev",
    )
