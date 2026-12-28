"""Server choices and legacy control ownership, independent of every game's database."""
from contextlib import closing
from pathlib import Path
import sqlite3

from engine import launch


_SCHEMA = """
BEGIN;
CREATE TABLE server_games(
    guild_id TEXT NOT NULL, game TEXT NOT NULL, set_by TEXT NOT NULL, set_at TEXT NOT NULL,
    PRIMARY KEY(guild_id, game));
CREATE TABLE server_default(
    guild_id TEXT PRIMARY KEY NOT NULL, game TEXT NOT NULL, set_by TEXT NOT NULL, set_at TEXT NOT NULL);
CREATE TABLE channel_games(
    channel_id TEXT PRIMARY KEY NOT NULL, guild_id TEXT NOT NULL, game TEXT NOT NULL,
    set_by TEXT NOT NULL, set_at TEXT NOT NULL);
CREATE TABLE legacy(
    application_id TEXT PRIMARY KEY NOT NULL, game TEXT NOT NULL,
    lineage TEXT NOT NULL, recorded_at TEXT NOT NULL);
PRAGMA user_version = 1;
COMMIT;
"""


class BotStore:
    def __init__(self, path: Path):
        self.path = launch.os_path(path).absolute()

    def check_paths(self, files: set[Path], sheets: set[Path], sidecars: tuple[str, ...]) -> None:
        """Keep the store and its SQLite companions separate from every declaration."""
        def family(path):
            yield path
            for suffix in sidecars:
                yield Path(str(path) + suffix)

        try:
            targets = set()
            for path in family(self.path):
                if path.is_symlink() or (path.is_file() and path.stat().st_nlink != 1):
                    raise SystemExit("The bot store and its sidecars require separate files without links.")
                targets.add(path.resolve())
            for path in files | sheets:
                base = launch.os_path(path)
                resolved = base.resolve()
                if path in sheets and any(target.is_relative_to(resolved) for target in targets):
                    raise SystemExit("File collision between the bot store and a sheets folder.")
                names = set(family(resolved))
                if base.is_symlink():
                    names.update(family(base.parent.resolve() / base.name))
                for name in names:
                    if name in targets or (name.is_symlink() and name.resolve() in targets):
                        raise SystemExit("File collision between the bot store and an installation path.")
        except (OSError, RuntimeError, ValueError) as exc:
            launch.raise_if_fatal(exc)
            raise SystemExit("Cannot verify bot store paths.") from None

    def initialize(self) -> None:
        """Let SQLite roll back an interrupted first commit before checking the schema."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db:
            version, = db.execute("PRAGMA user_version").fetchone()
            if version == 0 and db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None:
                db.executescript(_SCHEMA)
            elif version != 1:
                raise RuntimeError("Unsupported bot store schema version (expected 1).")

    def load(self, application_id: str | None):
        """Snapshot server and channel choices before the gateway opens."""
        games: dict[str, set[str]] = {}
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            for guild, game in db.execute("SELECT guild_id, game FROM server_games"):
                games.setdefault(guild, set()).add(game)
            channels = dict(db.execute("SELECT channel_id, game FROM channel_games"))
            defaults = dict(db.execute("SELECT guild_id, game FROM server_default"))
            legacy = db.execute("SELECT game, lineage FROM legacy WHERE application_id=?", (application_id,)).fetchone()
        return {guild: frozenset(keys) for guild, keys in games.items()}, channels, defaults, legacy
