from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Iterable, Mapping, Optional

try:
    from dotenv import dotenv_values, load_dotenv
except ImportError:  # offline tools and installations without the optional dependency
    dotenv_values = load_dotenv = None

from engine import launch
from engine.game import Game
from engine.launch import RESERVED, current, names_original, os_path, same_file, token_bot_id, valid_id

if not launch._universal:
    # Preserve the separate launcher's eager text checks, before reading its file.
    from engine.text.i18n import render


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
PREFIX: str
_SIDECARS = ("-journal", "-wal", "-shm")


class ConfigurationError(RuntimeError):
    """Recoverable in a request. The universal launcher must stop the affected
    game at startup if its settings or storage checks fail.
    """


def _refusal(message: str) -> ConfigurationError | SystemExit:
    return ConfigurationError(message) if launch._universal else SystemExit(message)


def __getattr__(name):
    if name == "PREFIX":
        return GAME.env_prefix
    raise AttributeError(name)


def _prefix() -> str:
    # A test installation may override the module attribute.
    return PREFIX if "PREFIX" in globals() else GAME.env_prefix


def repo_root() -> Path:
    # engine/config.py -> engine -> repo root
    return Path(__file__).resolve().parents[1]


def _reserved_file(path: Path) -> bool:
    """Neither file of another installation may double as either of the original files."""
    if launch._universal:
        # No inherited settings. check_distinct checks the installation's actual paths.
        return names_original(path, repo_root() / RESERVED.env_file)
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
    except (OSError, RuntimeError, ValueError) as exc:
        if launch._universal:
            launch.raise_if_fatal(exc)
    message = f"Choose a separate file for {field} outside the first installation’s private files."
    if launch._universal:
        raise ConfigurationError(f"{GAME.title}: {message}")
    raise SystemExit(message)


def _load_dotenv() -> dict[str, str]:
    """Only the original launcher accepts an inherited token or an optional file."""
    prefix = _prefix()
    path = repo_root() / GAME.env_file
    if GAME.first_install:
        named = os.getenv(prefix + "ENV_FILE", "").strip()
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
    expected = values.get(prefix + "APPLICATION_ID") or ""
    if not valid_id(expected):
        raise SystemExit(f"Set {prefix}APPLICATION_ID to the numeric Discord application ID in {path}.")
    actual = token_bot_id(token)
    if GAME.test_token is not None and actual != expected:
        raise SystemExit(f"Use a test token whose bot ID matches {prefix}APPLICATION_ID.")
    if actual and actual != expected:
        raise SystemExit(f"The token for {GAME.title} does not match the configured application. Stopping before login.")
    return {k: v for k, v in values.items() if v is not None}


_universal_values: dict[str, str] | None = None
_files: dict[str, dict[str, str]] = {}
if not launch._universal:
    _files[current().key] = _load_dotenv()


def read_universal(path: Path, *, test_token=None) -> dict[str, str]:
    """Read the installation file without search, interpolation or inherited credentials."""
    try:
        target = os_path(path)
        if (target.is_symlink() or _reserved_file(target)
                or target.resolve().is_relative_to((repo_root() / RESERVED.data_dir).resolve())
                or not target.is_file() or target.stat().st_nlink != 1):
            raise SystemExit(f"Use a separate regular settings file for DISCORD_TOKEN: {path}")
        if dotenv_values is None:
            raise SystemExit(f"Install python-dotenv to read DISCORD_TOKEN in {path}.")
        with target.open(encoding="utf-8") as stream:
            values = dotenv_values(stream=stream, interpolate=False)
    except (OSError, RuntimeError, ValueError) as exc:
        launch.raise_if_fatal(exc)
        raise SystemExit(f"Cannot read DISCORD_TOKEN in {path}.") from None
    if test_token is not None:
        if "DISCORD_TOKEN" in values:
            raise SystemExit("Keep the shared test token out of the universal settings.")
        values["DISCORD_TOKEN"] = test_token
    token = values.get("DISCORD_TOKEN") or ""
    if "DISCORD_TOKEN" in os.environ or not token.strip() or "${" in token:
        raise SystemExit(f"Set DISCORD_TOKEN directly in {path} and remove it from the environment.")
    expected = values.get("BOT_APPLICATION_ID") or ""
    if not valid_id(expected):
        raise SystemExit(f"Set a numeric BOT_APPLICATION_ID in {path}.")
    actual = token_bot_id(token)
    if actual and actual != expected:
        raise SystemExit(f"DISCORD_TOKEN does not match BOT_APPLICATION_ID in {path}.")
    return {key: value for key, value in values.items() if value is not None}


def configure_universal(values: Mapping[str, str | None]) -> None:
    """Supply the single launcher's parsed file once, before building any game settings."""
    global _universal_values
    if not launch._universal or _universal_values is not None:
        raise RuntimeError("Supply universal settings before loading games.")
    _universal_values = {key: value for key, value in values.items() if value is not None}


def startup_message(message: str) -> str:
    """Only filenames are diagnostic values. Never echo credentials or other settings."""
    for key, value in (_universal_values or {}).items():
        if value.strip() and key != "GAMES" and not key.endswith(("_FILE", "_PATH", "_DIR")):
            message = message.replace(value.strip(), "[redacted]")
    return " ".join(message.split())


def _file() -> dict[str, str]:
    game = current()
    if game.key not in _files:
        if not launch._universal:
            _files[game.key] = _load_dotenv()
        else:
            if _universal_values is None:
                raise ConfigurationError(f"{game.title}: Supply universal settings before loading games.")
            _files[game.key] = {
                k: v for k, v in _universal_values.items()
                if k.startswith(game.env_prefix) or k in ("DISCORD_TOKEN", "BOT_APPLICATION_ID")
            }
    return _files[game.key]


def setting(name: str, default: str = "") -> str:
    """Only the original deployment takes values from the process environment."""
    if GAME.first_install and not launch._universal:
        return os.getenv(name, default)
    return _file().get(name, default)


def _data_dir() -> Path:
    root = repo_root() / GAME.data_dir
    if not GAME.first_install:
        original = (repo_root() / RESERVED.data_dir).resolve()
        resolved = os_path(root).resolve()
        if resolved.is_relative_to(original) or original.is_relative_to(resolved):
            raise _refusal(f"{GAME.title} needs a separate data directory.")
    return root


def private_path(path: Path) -> Path:
    """Keep other deployments' files under their own data directory, including through links."""
    if launch._universal or not GAME.first_install:
        path = os_path(path)
        root = None if GAME.first_install else _data_dir().resolve()
        if root is not None and not path.resolve().is_relative_to(root):
            raise _refusal(f"Use a separate file under {root} for {GAME.title}.")
        if path.is_symlink() or (path.is_file() and path.stat().st_nlink != 1):
            if launch._universal:
                raise ConfigurationError(f"{GAME.title} needs a separate file without symbolic or hard links: {path}")
            raise SystemExit(f"Use a separate file under {root} for {GAME.title}.")
    return path


def database_path(path: str) -> str:
    if launch._universal:
        # Always open the checked spelling, including for inspection and recovery.
        expected = settings.DB_PATH
        try:
            if (path and path != ":memory:" and not path.lower().startswith("file:")
                    and os_path(Path(path)).resolve() == expected
                    and Path(_checked_database(path)) == expected):
                return str(expected)
        except ConfigurationError:
            raise
        except (OSError, RuntimeError, ValueError):
            raise ConfigurationError(f"Cannot resolve the database path for {GAME.title}.") from None
        raise ConfigurationError(f"{GAME.title}: Use only the selected game's database.")
    return _checked_database(path)


def _checked_database(path: str) -> str:
    if (GAME.first_install and not launch._universal) or path == ":memory:":
        return path
    target = private_path(Path(path))
    if (target.resolve() == _data_dir().resolve() or _reserved_file(target)
            or same_file(target, repo_root() / GAME.env_file)):
        raise _refusal(f"{GAME.title} needs its own database path.")
    target = target.resolve()
    if not target.exists() and any(os.path.lexists(str(target) + suffix) for suffix in _SIDECARS):
        raise _refusal(f"Cannot create {target} for {GAME.title}. A SQLite sidecar already exists.")
    return str(target)


def kit_bot_id() -> Optional[str]:
    """A stray blank test ID must not turn the live service into a test instance."""
    raw = setting(_prefix() + "TEST_BOT_ID") if GAME.first_install else None
    return raw if raw is not None and raw.strip() else None


def _optional_int(name: str) -> Optional[int]:
    raw = setting(name).strip()
    return int(raw) if raw.isdigit() and int(raw) != 0 else None


def _database() -> Path:
    value = setting(_prefix() + "DB_PATH") or (repo_root() / GAME.db_default)
    if not launch._universal:
        return Path(value)
    if str(value) == ":memory:" or str(value).lower().startswith("file:"):
        raise ConfigurationError(f"{GAME.title}: Choose a database file for each game.")
    return private_path(Path(value)).resolve()


@dataclass(frozen=True)
class Settings:
    # Paths
    ROOT: Path = field(default_factory=repo_root)
    DATA_DIR: Path = field(default_factory=_data_dir)
    DB_PATH: Path = field(default_factory=_database)

    # Discord
    DISCORD_TOKEN: str = field(default_factory=lambda: setting("DISCORD_TOKEN"), repr=False)
    APPLICATION_ID: Optional[str] = field(default_factory=lambda: _file().get(
        "BOT_APPLICATION_ID" if launch._universal else _prefix() + "APPLICATION_ID"))
    # Optional: a development guild for instant slash-command sync. Never required.
    DISCORD_GUILD_ID: Optional[int] = field(default_factory=lambda: _optional_int(
        "DISCORD_GUILD_ID" if GAME.first_install and not launch._universal else _prefix() + "DISCORD_GUILD_ID"))
    DISCORD_GIVE: bool = field(default_factory=lambda: setting(_prefix() + "DISCORD_GIVE").strip() == "1")
    ISSUES_URL: str = field(default_factory=lambda: setting(_prefix() + "ISSUES_URL", GAME.issues_url).strip())

    DEFAULT_VARIANT: str = field(default_factory=lambda: setting(GAME.variant_env).strip() or GAME.default_variant)

    # Blank sheets for PDF export.
    SHEETS_DIR: Path = field(
        default_factory=lambda: private_path(Path(setting(_prefix() + "SHEETS_DIR") or (_data_dir() / "sheets")))
    )

    @property
    def has_discord_token(self) -> bool:
        return bool(self.DISCORD_TOKEN.strip())


_settings: dict[str, Settings] = {}
_lock = Lock()


@launch.register_proof_reset
def _reset_configuration():
    global _universal_values
    _universal_values = None
    _files.clear()
    _settings.clear()


def settings_for(game: Game) -> Settings:
    """Return a stable snapshot, also for startup before a request exists."""
    with launch.using(game):
        with _lock:
            if game.key not in _settings:
                try:
                    _settings[game.key] = Settings()
                except ConfigurationError:
                    raise
                except (OSError, RuntimeError, ValueError):
                    if not launch._universal:
                        raise
                    # Raw parser errors can include values. Only relay our own diagnostics.
                    raise ConfigurationError(f"Cannot read a settings path or number for {game.title}.") from None
            return _settings[game.key]


def _selected() -> Settings:
    game = current()
    return _settings.get(game.key) or settings_for(game)


class _CurrentSettings:
    """By-value imports follow the request. Never display or serialize the values."""

    __slots__ = ()

    def __getattr__(self, name):
        if name.startswith("_"):
            # In particular, vars(proxy) must never hand out the token.
            raise AttributeError(name)
        return getattr(_selected(), name)

    @property
    def __dataclass_fields__(self):
        return Settings.__dataclass_fields__

    @property
    def __class__(self):
        return Settings

    def __eq__(self, other):
        return _selected() == other

    def __reduce__(self):
        raise TypeError("Cannot pickle request settings.")


# Never call dataclasses.asdict or astuple on settings. Both read every field,
# including the token, through the proxy. A per-game snapshot is a plain frozen
# dataclass whose fields are also exposed by vars() and pickling.
settings = _CurrentSettings()
if not launch._universal:
    settings_for(current())


def check_distinct(games: Iterable[Game], *, content_files: Iterable[Path] | None = None,
                   bot_store: Path | None = None, bot_settings: Path | None = None,
                   game_settings: Mapping[str, Path] | None = None,
                   live_paths: Iterable[Path] = (), test_paths: Iterable[Path] = ()) -> None:
    """Check before opening any store. With just descriptions we can check explicit
    CONTENT_FILE overrides. Supply the full resolved content list for games with
    defaults or multiple inputs, and the opposite installation's live or test paths.
    Count the shared universal file once.
    """
    root = repo_root()
    databases = [("bot store", bot_store or root / "bot-data/bot.sqlite3")]
    reserved = [("bot settings", bot_settings or root / "bot.settings")]
    reserved.extend((f"{key} settings", path) for key, path in (game_settings or {}).items())
    paths, settings_checks = [], []
    for role, files in (("content", content_files or ()), ("live", live_paths), ("test", test_paths)):
        paths.extend((f"{role} file {i}", path) for i, path in enumerate(files, 1))
    for game in games:
        with launch.using(game):
            selected = settings_for(game)
            databases.append((f"{game.title} database", selected.DB_PATH))
            declared = root / game.env_file
            if declared != (game_settings or {}).get(game.key):
                reserved.append((f"{game.title} settings", declared))
            settings_checks.extend(((f"{game.title} data folder", selected.DATA_DIR),
                                    (f"{game.title} sheets folder", selected.SHEETS_DIR)))
            if override := setting(game.env_prefix + "CONTENT_FILE").strip():
                # Check even an unused override. The resolved list may already include it.
                checks = paths if content_files is None else settings_checks
                checks.append((f"{game.title} content", selected.DATA_DIR / override))
    # This startup-only check stops the installation before any database opens.
    # Reserve SQLite's companion names even if neither file exists yet.
    paths = reserved + paths + databases
    try:
        for role, database in databases:
            base = os_path(database).resolve()
            paths.extend((f"{role} sidecar", Path(str(base) + suffix)) for suffix in _SIDECARS)
        # Folders may be shared. They still must never name a settings file.
        for index, (role, path) in enumerate(paths + settings_checks):
            for other_role, other in (paths[:index] if index < len(paths) else reserved):
                if same_file(path, other):
                    raise SystemExit(f"File collision between {role} ({path}) and {other_role} ({other}).")
    except (OSError, RuntimeError, ValueError) as exc:
        launch.raise_if_fatal(exc)
        raise SystemExit(f"Cannot verify installation paths for {role}.") from None
