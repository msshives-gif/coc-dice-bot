"""Shared test fixtures (stdlib only)."""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from functools import lru_cache
from pathlib import Path
from typing import Iterable, List, Optional



_TEMPLATES: dict = {}
_real_mkdir = Path.mkdir


@contextmanager
def default_ruleset(value):
    """Restore the one setting used by the fixture without rewriting the whole process environment."""
    key = "COC_DEFAULT_RULESET"
    before = os.environ.get(key)
    os.environ[key] = value
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = before


@lru_cache(maxsize=1)
def _prepared_play_game():
    from engine.discord.bot import prepare_game

    return prepare_game()


def play_bot(path):
    """Share the standalone game's declaration checks only in ordinary play fixtures.

    Each test still builds its own bot, commands, cogs and views. Explicit starts and
    restarts use GameBot directly so changed declarations are validated there.
    """
    from unittest.mock import patch
    from cocbot.coc import GAME
    from engine import launch
    from engine.discord import bot, recovery

    if launch.current() is not GAME or launch._universal:
        return bot.GameBot(db_path=path)
    # Reinstall any routes that were reset between fixtures.
    recovery.prepare_decisions()
    prepared = _prepared_play_game()
    with patch.object(bot, "prepare_game", lambda: prepared):
        return bot.GameBot(db_path=path)


def mkdir_unless_there(self, mode=0o777, parents=False, exist_ok=False):
    """Skip failed mkdir calls for existing folders, including in offline child processes."""
    if exist_ok and mode == 0o777:
        # Named in-memory databases have "." as their parent. Windows keeps
        # the current directory open, so it cannot disappear between calls.
        if (os.name == "nt" and not self.parts) or os.path.isdir(self):
            return
    _real_mkdir(self, mode, parents, exist_ok)


@contextmanager
def shared_file_schema(path):
    """Keep the parsed schema between presses without sharing a cache between readers.

    Only the idle keeper and one live connection may use this cache. An overlapping
    connection (including a worker thread) takes its own cache and therefore meets
    SQLite's normal file locks, including when a reader delays a writer's commit.
    """
    from threading import get_ident
    from unittest.mock import patch
    from engine.storage.connection import _GameConnection

    name = str(Path(path).resolve())
    uri = Path(name).as_uri() + "?mode=rw&cache=shared"
    connect = sqlite3.connect
    owner = get_ident()
    active = None

    class Cached:
        def deserialize(self, *args, **kwargs):
            raise AssertionError("Replacing a database image needs prepared_db(..., share_schema=False)")

        def close(self):
            nonlocal active
            super().close()
            if active is self:
                active = None

    class CachedConnection(Cached, sqlite3.Connection):
        pass

    class CachedRequest(Cached, _GameConnection):
        """Keep the engine's commit and context manager hooks on request connections."""

    def open_db(database, *args, **kwargs):
        nonlocal active
        if (database == name and active is None and get_ident() == owner and not args
                and kwargs.keys() <= {"timeout", "uri", "factory"} and not kwargs.get("uri")
                and kwargs.get("factory", sqlite3.Connection) in (sqlite3.Connection, _GameConnection)):
            factory = CachedRequest if kwargs.get("factory") is _GameConnection else CachedConnection
            active = connect(uri, **dict(kwargs, uri=True, factory=factory))
            return active
        return connect(database, *args, **kwargs)

    with closing(connect(uri, uri=True)), patch.object(sqlite3, "connect", open_db):
        yield


@contextmanager
def fixed_database_path(path):
    """Share path validation only for a fixture whose file stays put throughout play."""
    from unittest.mock import patch
    from engine.storage import connection

    original = connection.database_path
    name = str(path)

    @lru_cache(maxsize=1)
    def checked():
        return original(name)

    def resolve(candidate):
        if candidate == name and os.path.isfile(name):
            return checked()
        return original(candidate)

    with patch.object(connection, "database_path", resolve), patch.object(Path, "mkdir", mkdir_unless_there):
        yield


def _write_until_killed(path, mode, ready):
    """Spawn without importing the Discord test module in each crash fixture."""
    from threading import Event
    from engine.storage.connection import connect
    with closing(connect(path)) as db:
        assert db.execute(f"PRAGMA journal_mode={mode}").fetchone()[0] == mode
        db.execute("PRAGMA cache_size=4")
        db.execute("PRAGMA wal_autocheckpoint=0")
        with db:
            db.execute("UPDATE control_generation SET generation=1")
        db.execute("UPDATE control_generation SET generation=2")
        # Spill dirty pages so the rollback journal really needs recovery.
        db.execute("CREATE TABLE unfinished(data BLOB)")
        db.execute("INSERT INTO unfinished VALUES(zeroblob(262144))")
        ready.set()
        Event().wait(30)


def check_orphan_upgrade(test, insert, error, *, through=None):
    """Start with one missing parent. A second violation must still abort the upgrade."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    from engine.bootstrap import bootstrap
    from engine.storage import migrate
    from engine.storage.connection import connect

    with closing(connect(":memory:")) as db, TemporaryDirectory() as folder:
        migrate.migrate(db, through=11)
        db.execute("PRAGMA foreign_keys=OFF")
        with db:
            db.execute(insert.format(999))
        db.execute("PRAGMA foreign_keys=ON")
        before = db.serialize()
        extra = Path(folder, "999_orphan.sql")
        extra.write_text("-- atomic batch\n" + insert.format(998) + ";", encoding="utf8")
        # Keep the injected violation in the batch under test, before later independent migrations.
        files = [m for m in migrate.discover() if through is None or m.step <= through]
        files.append(migrate.Migration(999, extra.name, extra))
        with patch.object(migrate, "discover", return_value=files), test.assertRaisesRegex(RuntimeError, error):
            bootstrap(db)
        test.assertEqual(db.serialize(), before)
        test.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        bootstrap(db)
        test.assertEqual(len(db.execute("PRAGMA foreign_key_check").fetchall()), 1)


def in_thread(interaction, channel_id, parent_id, kind=None):
    """Use any fixture's player, request and response objects in a thread."""
    from tests.fakes import fake_thread
    interaction.channel = fake_thread(channel_id, parent_id, kind)
    interaction.channel_id = channel_id
    return interaction


def _template() -> bytes:
    """The bytes of one really bootstrapped database, built once per test process.

    Building a database file from nothing costs about a third of a second (every migration, then
    the occupation catalogues), and most tests need one, so the suite builds one and hands each
    test its own copy. One is kept for each pair of catalogue files bootstrap would load (by path,
    size and time of change), because they decide what ends up in the database. Nothing is kept
    between test runs.
    """
    from engine.bootstrap import bootstrap
    from engine.storage.connection import connect
    from cocbot.occupations.catalogue import (
        configured_catalogue_path,
        configured_pulp_catalogue_path,
    )

    def stamp(p):
        if p is None or not p.exists():
            return (str(p), None)
        st = p.stat()
        return (str(p), st.st_size, st.st_mtime_ns)

    key = (stamp(configured_catalogue_path()), stamp(configured_pulp_catalogue_path()))
    if key not in _TEMPLATES:
        conn = connect(":memory:")
        try:
            bootstrap(conn)
            _TEMPLATES[key] = conn.serialize()
        finally:
            conn.close()
    return _TEMPLATES[key]


def fresh_db(path: Optional[str] = None) -> sqlite3.Connection:
    """A fully migrated database (in memory unless a path is given).

    A new database is a private copy of the template above. A path that already holds a database
    is opened and bootstrapped for real: that is a restart, and it must run what the bot runs.
    """
    from engine.bootstrap import bootstrap
    from engine.storage.connection import connect

    if path is None or path == ":memory:":
        conn = connect(":memory:")
        conn.deserialize(_template())
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn
    if os.path.exists(path) and os.path.getsize(path) > 0:
        conn = connect(path)
        bootstrap(conn)
        return conn
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(_template())
    return connect(path)


@lru_cache(maxsize=None)
def _prepared(template, seed):
    """Keep only immutable database images and IDs, never a live connection."""
    from engine.storage.connection import connect
    with closing(connect(":memory:")) as conn:
        conn.deserialize(template)
        ids = seed(conn)
        assert not conn.in_transaction, "fixture has uncommitted writes"
        return conn.serialize(), ids


def prepared_image(seed=None):
    """A seeded starting point for fixtures that open their own connections."""
    if seed is None:
        return _template(), None
    return _prepared(_template(), seed)


@contextmanager
def prepared_db(seed=None, *, in_memory=False, share_schema=True):
    """Give each play test a private copy, shared by its command connections.

    Without a seed it is the bootstrapped database. Use a normal file by default, including for
    tests of event ordering, threads and a commit against another connection's open read.
    Set share_schema=False for files whose image is replaced by deserialize: the
    parsed schema would belong to the old database, still open on the keeper.
    ``in_memory`` is a named in-memory database with SQLite's table locks, for fixtures that drive
    commands one after another: opening a file reads and parses the whole schema again (1.4 ms),
    while connections to the named database share one parsed schema. It stays open between button
    presses, and each command still opens its own connection and sees only what was committed.
    """
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    from uuid import uuid4

    image, ids = prepared_image(seed)
    if not in_memory:
        with TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bot.sqlite3")
            with open(path, "xb") as fh:
                fh.write(image)
            with shared_file_schema(path) if share_schema else nullcontext():
                yield path, ids
        return

    uri = f"file:play-{uuid4().hex}?mode=memory&cache=shared"
    connect = sqlite3.connect

    def open_db(database, *args, **kwargs):
        if database == uri:
            kwargs["uri"] = True
        return connect(database, *args, **kwargs)

    with closing(connect(uri, uri=True)) as keeper:
        with closing(connect(":memory:")) as source:
            source.deserialize(image)
            source.backup(keeper)
        with patch.object(sqlite3, "connect", open_db):
            yield uri, ids


class SeqRandom:
    """Deterministic stand-in for random.Random that returns queued values."""

    def __init__(self, values: Iterable[int]) -> None:
        self._values: List[int] = list(values)

    def randint(self, a: int, b: int) -> int:
        v = self._values.pop(0)
        assert a <= v <= b, f"queued {v} outside [{a}, {b}]"
        return v


# --- what was stored before a participant's roll could no longer be private -------------------------------
# /check hidden:true by a participant and a campaign's private roll_visibility no longer make anything private, so the
# rows they stored (a private roll and its Keeper's history line, a rules version saying private) are made here
# without a command, for the tests that read such rows.

def store_rules(conn: sqlite3.Connection, campaign_id: int, actor: object, **fields) -> int:
    """A new rules version of the campaign written by hand, the latest one changed by ``fields`` (e.g.
    roll_visibility="private", which set_rules now refuses). Returns its version number."""
    import json
    from cocbot.campaigns.rules import validate
    version, text = conn.execute("SELECT version, rules_json FROM campaign_rules WHERE campaign_id=? "
                                 "ORDER BY version DESC LIMIT 1", (int(campaign_id),)).fetchone()
    rules = validate({**json.loads(text), **fields})
    conn.execute("INSERT INTO campaign_settings (campaign_id, version, settings, created_by) VALUES (?, ?, ?, ?)",
                 (int(campaign_id), version + 1, rules.to_json(), str(actor)))
    conn.commit()
    return version + 1


def old_private_roll(conn: sqlite3.Connection, user_id: object, guild_id: object, channel_id: object, raw: str, *,
                     lang: str = "en", bonus_penalty: int = 0, difficulty: str = "regular", talents_on: bool = True,
                     declare: Optional[str] = None, request_id: Optional[object] = None, keeper_picked: bool = False):
    """A participant's private roll as /check hidden:true once made it, with the plan built by hand (the
    command's plan, then hidden) and rolled at the service level, as run_check did (``keeper_picked``: the effect
    declared was a Keeper's pick). Returns the CheckOutcome."""
    import dataclasses
    from cocbot.skill_names import specialization_title
    from cocbot.campaigns.checks import plan_check
    from cocbot.pulp.roll_talent_service import RollTalentService
    plan = dataclasses.replace(plan_check(conn, user_id, guild_id, channel_id, raw), hidden=True)
    plan = specialization_title(conn, plan, lang)
    return RollTalentService(conn).check(plan, user_id, guild_id=guild_id, channel_id=channel_id,
                                         bonus_penalty=bonus_penalty, difficulty=difficulty, talents_on=talents_on,
                                         declare=declare, request_id=request_id, keeper_picked=keeper_picked)


def roll_message(db_path: str, roll, display_name: str = "User", lang: str = "en") -> dict:
    """What /check sends for a stored roll: its embed, its buttons (when it has any) and ephemeral for a private one."""
    from apps.discord_bot.play.rolls.check_post import roll_embed
    from apps.discord_bot.play.rolls.roll_views import roll_view
    kwargs = {"embed": roll_embed(db_path, roll, display_name, lang)}
    view = roll_view(db_path, roll, display_name, lang)
    if view is not None:
        kwargs["view"] = view
    if roll.private:
        kwargs["ephemeral"] = True
    return kwargs


async def old_private_check(db_path: str, interaction, raw: str, *, bonus_penalty: int = 0,
                            difficulty: str = "regular", talents_on: bool = True, declare: Optional[str] = None) -> None:
    """What /check hidden:true once did for a participant, without the command: the roll made by
    old_private_roll (in the roller's language, with the interaction's id as its request id) and its message sent
    through ``interaction.response.send_message`` as /check sent it."""
    from engine.storage.connection import get_conn
    from engine.text.preferences import get_language
    with get_conn(db_path) as conn:
        lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
        out = old_private_roll(conn, interaction.user.id, interaction.guild_id, interaction.channel_id, raw,
                               lang=lang, bonus_penalty=bonus_penalty, difficulty=difficulty, talents_on=talents_on,
                               declare=declare, request_id=interaction.id)
    if out.roll is None:
        raise AssertionError("an old private roll is made at once (a hidden roll never asked a Keeper)")
    await interaction.response.send_message(**roll_message(db_path, out.roll, interaction.user.display_name, lang))


# --- the weapon question a weapon-skill roll asks before the dice ---------------------------------

def posted(run, i, it, value: str = "none"):
    """The call that posted a /check (or an opposed roll's start) made through interaction ``i``, in the shape
    response.calls holds: ("send_message", args, kwargs). A weapon-skill roll is asked its weapon first (i's response
    is that private question): it is answered with ``value`` (a select value: "none" is No weapon, confirmed past its
    warning) through interactions made by ``it()``, and the post is that answer's first follow-up. A roll that asks
    nothing: i's own response."""
    from engine.discord.attacks import OptionView
    call = i.response.calls[0]
    view = call[2].get("view")
    if not isinstance(view, OptionView):
        return call
    answer = it()
    view.select._values = [value]
    run(view.select.callback(answer))
    if value == "none":
        answer = it()
        run(view.none_button.callback(answer))
    a, k = answer.followup.calls[0]
    posted.rest = answer.followup.calls[1:]
    return ("send_message", a, k)


def as_posted(run, i, it, value: str = "none"):
    """posted(), as an interaction that answered the command itself: its response.calls hold the post, its
    followup.calls what came after it (i itself when nothing was asked)."""
    from types import SimpleNamespace
    from engine.discord.attacks import OptionView
    if not i.response.calls or not isinstance(i.response.calls[0][2].get("view"), OptionView):
        return i
    call = posted(run, i, it, value)
    return SimpleNamespace(id=i.id, user=i.user, response=SimpleNamespace(calls=[call]),
                           followup=SimpleNamespace(calls=list(posted.rest)))


def archive_after_windows(service, owner, character):
    """Advance only the archive clock. The original post can still be pressed on its own clock."""
    import time
    from unittest.mock import patch

    with patch("time.time", return_value=time.time() + 86400):
        service.archive(owner, character)
