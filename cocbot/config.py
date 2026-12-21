from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


def repo_root() -> Path:
    # cocbot/config.py -> cocbot -> repo root
    return Path(__file__).resolve().parents[1]


def _load_dotenv() -> None:
    """Load COC_ENV_FILE or, by default, ``<repo>/.env`` if python-dotenv is installed.

    Real environment variables always win over the file. A COC_ENV_FILE naming no file stops the start: falling back
    to ``.env`` or the defaults would run with settings nobody chose.
    """
    named = os.getenv("COC_ENV_FILE", "").strip()
    if named and not Path(named).is_file():
        from cocbot.i18n import render
        raise SystemExit(render("sfc_env_file_missing", path=named))
    try:
        from dotenv import load_dotenv
    except ImportError:  # optional dependency
        return
    load_dotenv(named or repo_root() / ".env", override=False)


_load_dotenv()


def kit_bot_id() -> Optional[str]:
    """COC_TEST_BOT_ID as set, or None when it is unset or blank: a stray empty line in the live service's file must
    not make it a test instance (scripts/run_test_bot.py refuses a blank one for a test start)."""
    raw = os.getenv("COC_TEST_BOT_ID")
    return raw if raw is not None and raw.strip() else None


def _optional_int(name: str) -> Optional[int]:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw.isdigit() and int(raw) != 0 else None


@dataclass(frozen=True)
class Settings:
    # Paths
    ROOT: Path = field(default_factory=repo_root)
    DATA_DIR: Path = field(default_factory=lambda: repo_root() / "data")
    DB_PATH: Path = field(
        default_factory=lambda: Path(os.getenv("COC_DB_PATH") or (repo_root() / "data" / "coc_bot.sqlite3"))
    )

    # Dashboard
    DASHBOARD_HOST: str = field(default_factory=lambda: os.getenv("COC_DASH_HOST", "127.0.0.1"))
    DASHBOARD_PORT: int = field(default_factory=lambda: int(os.getenv("COC_DASH_PORT", "8000")))

    # Discord
    DISCORD_TOKEN: str = field(default_factory=lambda: os.getenv("DISCORD_TOKEN", ""))
    # Optional: a development guild for instant slash-command sync. Never required.
    DISCORD_GUILD_ID: Optional[int] = field(default_factory=lambda: _optional_int("DISCORD_GUILD_ID"))
    ISSUES_URL: str = field(default_factory=lambda: os.getenv(
        "COC_ISSUES_URL", "https://github.com/msshives-gif/coc-dice-bot/issues/new").strip())

    # Ruleset for new investigators and campaigns ("coc7e" or "pulp"). Display only: the
    # services read it at call time through cocbot.rulesets.default_ruleset().
    DEFAULT_RULESET: str = field(default_factory=lambda: os.getenv("COC_DEFAULT_RULESET", "coc7e").strip() or "coc7e")

    # the folder holding the blank sheets for /character pdf (standard.pdf, pulp.pdf, optional cjk.ttf).
    SHEETS_DIR: Path = field(
        default_factory=lambda: Path(os.getenv("COC_SHEETS_DIR") or (repo_root() / "data" / "sheets"))
    )

    @property
    def has_discord_token(self) -> bool:
        return bool(self.DISCORD_TOKEN.strip())


settings = Settings()
