from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

try:
    from dotenv import dotenv_values, load_dotenv
except ImportError:  # offline tools and installations without the optional dependency
    dotenv_values = load_dotenv = None

from engine.text.i18n import render
from engine.launch import RESERVED, current, names_original, os_path, same_file, token_bot_id, valid_id


class _CurrentGame:
    """An imported GAME follows the request. Use current() to keep a particular game."""

    __slots__ = ()

    def __getattr__(self, name):
        return getattr(current(), name)

    # dataclasses.replace checks the type for fields, then constructs obj.__class__.
    # Give it the actual description's fields and class, including any subclass.
    @property
    def __dataclass_fields__(self):
        return current().__dataclass_fields__

    @property
    def __class__(self):
        return type(current())

    def __eq__(self, other):
        return current() == other

    def __reduce__(self):
        raise TypeError("Pickle current() to save a particular game.")


GAME = _CurrentGame()
PREFIX = GAME.env_prefix


def repo_root() -> Path:
    # engine/config.py -> engine -> repo root
    return Path(__file__).resolve().parents[1]


def _reserved_file(path: Path) -> bool:
    """Neither file of another installation may double as either of the original files."""
    settings_path = os.getenv(RESERVED.env_prefix + "ENV_FILE", "").strip()
    db_path = os.getenv(RESERVED.env_prefix + "DB_PATH")
    return (names_original(path, repo_root() / RESERVED.env_file)
            or any(same_file(path, Path(p)) for p in (settings_path, db_path) if p))


def checked_input_path(path: Path, field: str) -> Path:
    """External read-only inputs may live elsewhere, outside the original installation's private files."""
    try:
        target = os_path(path)
        resolved = target.resolve()
        if (not _reserved_file(target) and not resolved.is_relative_to((repo_root() / RESERVED.data_dir).resolve())
                and (not resolved.is_file() or resolved.stat().st_nlink == 1)):
            return resolved
    except (OSError, RuntimeError, ValueError):
        pass
    raise SystemExit(f"Choose a separate file for {field} outside the first installation’s private files.")


def _load_dotenv() -> dict[str, str]:
    """Only the original launcher accepts an inherited token or an optional file."""
    path = repo_root() / GAME.env_file
    if GAME.first_install:
        named = os.getenv(PREFIX + "ENV_FILE", "").strip()
        if named and not Path(named).is_file():
            raise SystemExit(render("sfc_env_file_missing", path=named))
        if load_dotenv:
            load_dotenv(named or path, override=False)
        return {}  # Settings reads the environment at construction, as before.

    # Use the declared file alone. Do not let dotenv search parents, expand an
    # inherited secret or silently prefer one already in the process.
    try:
        if (path.is_symlink() or _reserved_file(path)
                or os_path(path).resolve().is_relative_to((repo_root() / RESERVED.data_dir).resolve())):
            raise SystemExit(f"{GAME.title} needs its own settings file.")
        if not path.is_file():
            raise SystemExit(f"{GAME.title} settings file is missing: {path}")
        if path.stat().st_nlink != 1:
            raise SystemExit(f"{GAME.title} needs its own settings file.")
        if dotenv_values is None:
            raise SystemExit(f"Install python-dotenv to load settings for {GAME.title}.")
        with path.open(encoding="utf-8") as stream:
            values = dotenv_values(stream=stream, interpolate=False)
    except (OSError, RuntimeError, UnicodeError):
        raise SystemExit(f"Cannot read {GAME.title} settings file: {path}") from None
    token = values.get("DISCORD_TOKEN") or ""
    if GAME.test_token is not None and not token.strip() and "DISCORD_TOKEN" not in os.environ:
        # Only the test launcher supplies this reader. Keep every other setting local.
        token = values["DISCORD_TOKEN"] = GAME.test_token()
    if "DISCORD_TOKEN" in os.environ or not token.strip() or "${" in token:
        raise SystemExit(f"Set DISCORD_TOKEN directly in {path} and remove it from the environment.")
    expected = values.get(PREFIX + "APPLICATION_ID") or ""
    if not valid_id(expected):
        raise SystemExit(f"Set {PREFIX}APPLICATION_ID to the numeric Discord application ID in {path}.")
    actual = token_bot_id(token)
    if GAME.test_token is not None and actual != expected:
        raise SystemExit(f"Use a test token whose bot ID matches {PREFIX}APPLICATION_ID.")
    if actual and actual != expected:
        raise SystemExit(f"The token for {GAME.title} identifies bot {actual}, expected {expected}. Stopping before login.")
    return {k: v for k, v in values.items() if v is not None}


_file = _load_dotenv()


def setting(name: str, default: str = "") -> str:
    """Only the original deployment takes values from the process environment."""
    if GAME.first_install:
        return os.getenv(name, default)
    return _file.get(name, default)


def _data_dir() -> Path:
    root = repo_root() / GAME.data_dir
    if not GAME.first_install:
        original = (repo_root() / RESERVED.data_dir).resolve()
        resolved = os_path(root).resolve()
        if resolved.is_relative_to(original) or original.is_relative_to(resolved):
            raise SystemExit(f"{GAME.title} needs a separate data directory.")
    return root


def private_path(path: Path) -> Path:
    """Keep other deployments' files under their own data directory, including through links."""
    if not GAME.first_install:
        path = os_path(path)
        root = _data_dir().resolve()
        if (not path.resolve().is_relative_to(root) or path.is_symlink()
                or (path.is_file() and path.stat().st_nlink != 1)):
            raise SystemExit(f"Use a separate file under {root} for {GAME.title}.")
    return path


def database_path(path: str) -> str:
    if GAME.first_install or path == ":memory:":
        return path
    target = private_path(Path(path))
    if (target.resolve() == _data_dir().resolve() or _reserved_file(target)
            or same_file(target, repo_root() / GAME.env_file)):
        raise SystemExit(f"{GAME.title} needs its own database path.")
    target = target.resolve()
    if not target.exists() and any(os.path.lexists(str(target) + suffix) for suffix in ("-journal", "-wal", "-shm")):
        raise SystemExit(f"Cannot create {target} for {GAME.title}. A SQLite sidecar already exists.")
    return str(target)


def kit_bot_id() -> Optional[str]:
    """A stray blank test ID must not turn the live service into a test instance."""
    raw = os.getenv(PREFIX + "TEST_BOT_ID") if GAME.first_install else None
    return raw if raw is not None and raw.strip() else None


def _optional_int(name: str) -> Optional[int]:
    raw = setting(name).strip()
    return int(raw) if raw.isdigit() and int(raw) != 0 else None


@dataclass(frozen=True)
class Settings:
    # Paths
    ROOT: Path = field(default_factory=repo_root)
    DATA_DIR: Path = field(default_factory=_data_dir)
    DB_PATH: Path = field(
        default_factory=lambda: Path(setting(PREFIX + "DB_PATH") or (repo_root() / GAME.db_default))
    )

    # Discord
    DISCORD_TOKEN: str = field(default_factory=lambda: setting("DISCORD_TOKEN"), repr=False)
    APPLICATION_ID: Optional[str] = field(default_factory=lambda: _file.get(PREFIX + "APPLICATION_ID"))
    # Optional: a development guild for instant slash-command sync. Never required.
    DISCORD_GUILD_ID: Optional[int] = field(default_factory=lambda: _optional_int(
        "DISCORD_GUILD_ID" if GAME.first_install else PREFIX + "DISCORD_GUILD_ID"))
    ISSUES_URL: str = field(default_factory=lambda: setting(PREFIX + "ISSUES_URL", GAME.issues_url).strip())

    DEFAULT_VARIANT: str = field(default_factory=lambda: setting(GAME.variant_env).strip() or GAME.default_variant)

    # Blank sheets for PDF export.
    SHEETS_DIR: Path = field(
        default_factory=lambda: private_path(Path(setting(PREFIX + "SHEETS_DIR") or (_data_dir() / "sheets")))
    )

    @property
    def has_discord_token(self) -> bool:
        return bool(self.DISCORD_TOKEN.strip())


settings = Settings()
