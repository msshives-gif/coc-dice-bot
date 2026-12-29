"""Server choices and legacy control ownership, independent of every game's database."""
import asyncio
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import NamedTuple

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


def _upgrade(db):
    db.execute("BEGIN IMMEDIATE")
    db.execute("""CREATE TABLE published(
        application_id TEXT NOT NULL, guild_id TEXT NOT NULL, digest TEXT NOT NULL,
        owners TEXT NOT NULL, published_at TEXT NOT NULL, day TEXT NOT NULL, created INTEGER NOT NULL,
        PRIMARY KEY(application_id, guild_id))""")
    db.execute("""CREATE TABLE known_roots(
        application_id TEXT NOT NULL, game TEXT NOT NULL, payload TEXT NOT NULL,
        digest TEXT NOT NULL, recorded_at TEXT NOT NULL, PRIMARY KEY(application_id, game))""")
    db.execute("PRAGMA user_version = 2")


def owners_of(owners, name):
    """The empty string reserves a possible create without claiming an owner."""
    value = owners.get(name)
    if isinstance(value, list):
        return tuple(value)
    return (value,) if value else ()


class Published(NamedTuple):
    digest: str
    owners: dict[str, str | list[str]]
    published_at: str
    day: str
    created: int

    @property
    def uncertain(self):
        return not self.digest


class Choices(NamedTuple):
    games: frozenset[str]
    channels: dict[str, str]
    default: str | None


def _choices(db, guild):
    games = db.execute("SELECT game FROM server_games WHERE guild_id=?", (guild,))
    channels = db.execute("SELECT channel_id, game FROM channel_games WHERE guild_id=?", (guild,))
    default = db.execute("SELECT game FROM server_default WHERE guild_id=?", (guild,)).fetchone()
    return Choices(frozenset(key for key, in games), dict(channels), default and default[0])


class Change:
    """A server's choices under BEGIN IMMEDIATE. Only a completed change has an after snapshot."""

    def __init__(self, db, guild, actor):
        self.db = db
        self.guild = guild
        self.stamp = (str(actor), datetime.now(timezone.utc).isoformat())
        self.before = _choices(db, guild)

    def enable(self, game):
        self.db.execute("INSERT INTO server_games VALUES (?, ?, ?, ?)", (self.guild, game, *self.stamp))

    def disable(self, game):
        for table in ("channel_games", "server_default", "server_games"):
            self.db.execute(f"DELETE FROM {table} WHERE guild_id=? AND game=?", (self.guild, game))

    def choose(self, game, channel=None):
        if game and game not in self.before.games:
            raise ValueError("Game is off on this server.")
        if channel is None:
            if game:
                self.db.execute("INSERT OR REPLACE INTO server_default VALUES (?, ?, ?, ?)",
                                (self.guild, game, *self.stamp))
            else:
                self.db.execute("DELETE FROM server_default WHERE guild_id=?", (self.guild,))
        elif game:
            self.db.execute("""INSERT INTO channel_games VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET game=excluded.game, set_by=excluded.set_by,
                set_at=excluded.set_at WHERE guild_id=excluded.guild_id""", (channel, self.guild, game, *self.stamp))
            if not self.db.execute("SELECT changes()").fetchone()[0]:
                raise ValueError("Channel belongs to another server.")
        else:
            self.db.execute("DELETE FROM channel_games WHERE guild_id=? AND channel_id=?", (self.guild, channel))


class BotStore:
    def __init__(self, path: Path):
        self.path = launch.os_path(path).absolute()
        self.lock = asyncio.Lock()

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
                version = 1
            if version == 1:
                with db:
                    _upgrade(db)
            elif version != 2:
                raise RuntimeError("Unsupported bot store schema version (expected 1 or 2).")

    def record_legacy(self, application, game, lineage):
        """A replacement database must never inherit an earlier database's buttons."""
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db, db:
            db.execute("INSERT INTO legacy VALUES (?,?,?,?) ON CONFLICT(application_id) DO NOTHING",
                       (application, game, lineage, datetime.now(timezone.utc).isoformat()))
            return db.execute("SELECT game, lineage FROM legacy WHERE application_id=?", (application,)).fetchone()

    def load(self, application_id: str | None):
        """Snapshot server and channel choices before the gateway opens."""
        games: dict[str, set[str]] = {}
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            db.execute("BEGIN")
            for guild, game in db.execute("SELECT guild_id, game FROM server_games"):
                games.setdefault(guild, set()).add(game)
            channels = dict(db.execute("SELECT channel_id, game FROM channel_games"))
            defaults = dict(db.execute("SELECT guild_id, game FROM server_default"))
            legacy = db.execute("SELECT game, lineage FROM legacy WHERE application_id=?", (application_id,)).fetchone()
            published = {g: Published(digest, json.loads(owners), stamp, day, count)
                         for g, digest, owners, stamp, day, count in db.execute(
                             "SELECT guild_id, digest, owners, published_at, day, created FROM published "
                             "WHERE application_id=? AND digest!='removed'", (application_id,))}
            known = {key: json.loads(payload) for key, payload in db.execute(
                "SELECT game, payload FROM known_roots WHERE application_id=?", (application_id,))}
        return {guild: frozenset(keys) for guild, keys in games.items()}, channels, defaults, legacy, published, known

    @asynccontextmanager
    async def writer(self):
        await asyncio.wait_for(self.lock.acquire(), timeout=1)
        try:
            with closing(sqlite3.connect(self.path, timeout=0)) as db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            self.lock.release()

    def preview(self, guild):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
            db.execute("BEGIN")
            return _choices(db, guild)

    @contextmanager
    def change(self, db, guild, actor):
        change = Change(db, guild, actor)
        yield change
        # Another connection can take an exclusive lock between commit and readback.
        fallback = _choices(db, guild)
        db.commit()
        try:
            db.execute("BEGIN")
            change.after = _choices(db, guild)
        except sqlite3.Error:
            change.after = fallback

    def record(self, db, application, guild, row, roots):
        db.execute("INSERT OR REPLACE INTO published VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (application, guild, row.digest, json.dumps(row.owners), row.published_at, row.day, row.created))
        for key, (payload, digest) in roots.items():
            db.execute("INSERT OR REPLACE INTO known_roots VALUES (?, ?, ?, ?, ?)",
                       (application, key, json.dumps(payload), digest, row.published_at))
        db.commit()

    def usage(self, db, application, guild, day):
        row = db.execute("SELECT created FROM published WHERE application_id=? AND guild_id=? AND day=?",
                         (application, guild, day)).fetchone()
        return row[0] if row else 0

    def remove(self, db, application, guild):
        # Rejoining can require all names to be created again on the same UTC day.
        db.execute("UPDATE published SET digest='removed', owners='{}', published_at='' "
                   "WHERE application_id=? AND guild_id=?", (application, guild))
        db.commit()
