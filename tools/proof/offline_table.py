"""Offline table installed by journal_adapter.open_table. The adapter supplies content and seed hooks."""
import ast
import atexit
from contextlib import closing, contextmanager
import datetime as dt
from dataclasses import replace
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

source = Path.cwd()
host = globals().get("host")
roots = (str(source), source.as_posix())
installation = packages[key]
for module in (installation.description, installation.launcher):
    if not source.joinpath(*module.split(".")).with_suffix(".py").is_file():
        sys.exit(f"Missing {module} in the checkout for {key}")
sys.dont_write_bytecode = True
sys.path[:] = [str(source)] + [p for p in sys.path if Path(p).resolve() != source] + [str(source / "tests")]
for other, entry in packages.items():
    if not host and other != key:
        sys.modules[entry.rules] = sys.modules[entry.discord] = None
for name in tuple(os.environ):
    if name.startswith(tuple(k.upper() + "_" for k in packages) + ("DISCORD_",)):
        del os.environ[name]

# Keep SQL defaults, comparisons and Python deadlines on the same timeline.
# A separate unpatched connection does SQLite's own formatting and date arithmetic.
real_datetime = dt.datetime
formatter = sqlite3.connect(":memory:")
sqlite_open = sqlite3.connect


class Clock(real_datetime):
    @classmethod
    def now(cls, tz=None):
        return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)


epoch = Clock(2026, 1, 15, 12, tzinfo=dt.timezone.utc)
instant = epoch
restart_case = True


def strftime(*args):
    args = tuple(instant.isoformat() if v == "now" else v for v in args)
    return formatter.execute("select strftime(" + ",".join("?" * len(args)) + ")", args).fetchone()[0]


def timed_db(database, *args, **kw):
    if isinstance(database, str) and database.startswith("file:"):
        kw["uri"] = True
    db = sqlite_open(database, *args, **kw)
    db.create_function("strftime", -1, strftime)
    return db


def borrow(path, *names):
    """Top-level definitions from a test script, without running the script (it plays its scenarios on import)."""
    tree = ast.parse(path.read_text("utf8"), str(path))
    wanted = [n for n in tree.body if getattr(n, "name", None) in names or (
        isinstance(n, ast.Assign) and any(getattr(t, "id", None) in names for t in n.targets))]
    namespace = {"__file__": str(path), "json": json, "Path": Path}
    exec(compile(ast.Module(wanted, []), str(path), "exec"), namespace)
    missing = set(names) - namespace.keys()
    if missing:
        raise LookupError(f"{path.name} no longer defines {sorted(missing)}")
    return [namespace[n] for n in names]


folder = host.folder / key if host else Path(tempfile.mkdtemp(prefix=key + "-proof-"))
if not host:
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
settings = folder / "settings"
APPLICATION = 432
description = importlib.import_module(packages[key].description)
if not host:
    settings.write_text(f"DISCORD_TOKEN=offline\n{description.GAME.env_prefix}APPLICATION_ID={APPLICATION}\n"
                        f"{description.GAME.env_prefix}DISCORD_GIVE=1\n", encoding="utf8")
hooks.populate(harness)

from engine import version
version.bot_version = lambda root: "123456789abc"

if not host:
    dt.datetime = Clock
    from engine.launch import choose

    description.GAME = replace(description.GAME, issues_url="https://example.invalid/issue", env_file=str(settings), data_dir=str(folder), db_default=str(folder / (key + ".db")))
    choose(description.GAME)
    description.GAME.resolve_startup()

import discord
from engine.bootstrap import bootstrap
from engine.discord import announcer, recovery
from engine.discord.bot import GameBot
from engine.rolling import dice as game_dice
from engine.storage import connection as storage
from engine.storage.connection import connect
from engine.text import i18n, neutral, preferences
from fakes import FakeFollowup, FakeResponse, as_discord, set_input
from roll_screen_game import A as HERO, B as PEER, C as THIRD, HERE
hooks.load(harness)

for module in list(sys.modules.values()):
    if (getattr(module, "__name__", "").split(".")[0] in {"apps", "engine", packages[key].rules, "tests"}
            and getattr(module, "__file__", None)):
        if not Path(module.__file__).resolve().is_relative_to(source):
            sys.exit(f"import from outside checkout: {module.__file__}")

P, E, T = "hero", "peer", "third"
OTHER = 923                       # another channel, for testing delivery
GUILD = 900000000000000001
USERS = {P: HERO, E: PEER, T: THIRD}
dead_buttons = SimpleNamespace(_TASKS=())   # every old control goes through engine/discord/recovery.py
cases = []                                  # the casebook is tools/proof/cases/
SeqRandom = __import__("helpers").SeqRandom


def choice(value):
    return SimpleNamespace(value=value, name=str(value))


def interaction(user_id, channel_id, interaction_id, message=None):
    return SimpleNamespace(id=interaction_id, user=SimpleNamespace(id=user_id, display_name="User", bot=False),
                           guild_id=GUILD, channel_id=channel_id, response=FakeResponse(), followup=FakeFollowup(),
                           locale=None, message=message, namespace=SimpleNamespace())


play = SimpleNamespace(GUILD=GUILD, choice=choice, it=interaction)


class Attachment:
    def __init__(self, value, data):
        self.value, self.data, self.size = value + ".pdf", data, len(data)

    async def read(self):
        return self.data


def encode(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


# --- the database ------------------------------------------------------------------------------------------

def check_tables(db):
    """Only this game's migrations and the shared migrations may supply tables."""
    declared = set()
    for directory in description.GAME.schema.folders:
        for path in (source / directory).glob("[0-9]*.sql"):
            sql = path.read_text(encoding="utf-8")
            declared.update(re.findall(r'(?i)\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?["`[]?(\w+)', sql))
            declared.update(re.findall(r'(?i)\bRENAME\s+TO\s+["`[]?(\w+)', sql))
    found = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    extra = found - declared - {"sqlite_sequence", "schema_migrations"}
    if extra:
        raise RuntimeError(f"Unexpected tables for {key}: {sorted(extra)}")


def _template():
    with closing(connect(":memory:")) as db:
        applied = bootstrap(db)
        if not applied:
            raise RuntimeError("expected a fresh database for the selected game")
        check_tables(db)
        return db.serialize()


TEMPLATE = None if host else _template()


FIRST = 1001     # the lowest stored number of an allocated table; below it a number names no row in any renumbering
RANGE = 500      # each allocated table numbers its rows from its own four-digit start


def number_ranges(db):
    """Every allocated table starts at 1001 + 500 per table, so a shown number names one table's row only and
    no stored number is short enough to be mistaken for a count. renumber.py moves the starts, keeping the widths."""
    tables = [name for name, sql in db.execute("SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name")
              if "AUTOINCREMENT" in (sql or "").upper()]
    # Reports have their own five-digit range. Some fixtures use every four-digit block.
    if "bug_reports" in tables:
        tables.remove("bug_reports")
        db.execute("INSERT INTO sqlite_sequence VALUES ('bug_reports', 10000)")
    # Keep old ranges stable when a game adds a table ahead of existing ones.
    last = getattr(hooks, "LAST_TABLES", ())
    tables.sort(key=lambda name: name in last)
    # The shift is within the last range, not after it.
    if FIRST + RANGE * (len(tables) - 1) + 450 > 9999:
        raise ValueError("too many allocated tables for four-digit ranges")
    for i, name in enumerate(tables):
        if db.execute(f'SELECT 1 FROM "{name}" LIMIT 1').fetchone():
            raise ValueError(f"unexpected template rows in {name}")
        db.execute("DELETE FROM sqlite_sequence WHERE name=?", (name,))
        db.execute("INSERT INTO sqlite_sequence VALUES (?,?)", (name, FIRST - 1 + RANGE * i))
    shift_rolls(db)
    db.commit()


@contextmanager
def prepared_db(seed=lambda db: None, *, in_memory=True):
    """A private named in-memory copy of the bootstrapped database, shared by the scenario's connections."""
    if host:
        yield host.fixture(key)
        return
    with closing(sqlite3.connect(":memory:")) as work:
        work.deserialize(TEMPLATE)
        work.execute("PRAGMA foreign_keys = ON")
        number_ranges(work)
        fixtures = seed(work)
        if work.in_transaction:
            raise RuntimeError("fixture has uncommitted writes")
        image = work.serialize()
    uri = f"file:{key}-{uuid4().hex}?mode=memory&cache=shared"
    original = storage.database_path
    with closing(sqlite3.connect(uri)) as keeper, patch.object(
            storage, "database_path", lambda path: uri if path == uri else original(path)):
        with closing(sqlite3.connect(":memory:")) as image_db:
            image_db.deserialize(image)
            image_db.backup(keeper)
        yield uri, fixtures


# --- Discord, offline ------------------------------------------------------------------------------------

class Missing(Exception):
    """A changed post may leave no next control. Keep the tape up to that point."""


def control(item):
    return {"type": item.type.name}


class Message:
    """A post in the channel, a private reply or a followup. screens.install wraps it as the recorded Post."""
    def __init__(self, game, private=False):
        self.game, self.id = game, next(game.ids)
        self.flags = SimpleNamespace(ephemeral=private)
        self.created_at, self.edited_at = instant, None
        self.view, self.content, self.embeds = None, "", []
        game.by_id[self.id] = self

    @property
    def channel_id(self):
        return self.place

    @property
    def channel(self):
        return self.game.room(self.place)

    async def edit(self, **kw):
        if "view" in kw:
            from fakes import check_controls
            check_controls(kw["view"])
        return self.record("edit", (), kw)

    def record(self, kind, args, kw):
        if "view" in kw:
            self.view = kw["view"]
            from fakes import check_controls
            check_controls(self.view)
        if "embed" in kw or "embeds" in kw:
            self.embeds = kw.get("embeds") or ([kw["embed"]] if kw.get("embed") else [])
        if args or "content" in kw:
            self.content = args[0] if args else kw["content"]
        data = dict(kind=kind, message=self.id, private=self.flags.ephemeral, content=self.content,
                    embeds=[e.to_dict() for e in self.embeds],
                    controls=[control(x) for x in self.view.children] if self.view else [])
        self.game.record(data, self.view, self)
        return self


class Response(FakeResponse):
    def __init__(self, game, interaction):
        super().__init__()
        self.game, self.i = game, interaction

    async def _record(self, kind, *args, **kw):
        await super()._record(kind, *args, **kw)
        if kind == "send_modal":
            form = args[0]
            self.game.record(dict(kind=kind, title=form.title, controls=[control(x) for x in form.children]),
                             form, self.i.message)
        elif kind == "defer":
            if kw.get("thinking"):
                self.i.reserved_private = kw.get("ephemeral", False)
            self.game.record(dict(kind=kind, private=kw.get("ephemeral", False)))
        else:
            msg = self.i.message if kind == "edit_message" else Message(self.game, kw.get("ephemeral", False))
            self.i.original = msg.record(kind, args, kw)

    async def send_message(self, *a, **kw):
        await super().send_message(*a, **kw)
        if kw.get("ephemeral") and (callback := getattr(self.game, "on_private", None)):
            del self.game.on_private
            callback()
        return self.i.original

    async def edit_message(self, *a, **kw):
        await super().edit_message(*a, **kw)
        return self.i.original


class Followup(FakeFollowup):
    def __init__(self, game):
        super().__init__()
        self.game = game

    async def send(self, *a, **kw):
        await super().send(*a, **kw)
        return Message(self.game, kw.get("ephemeral", False)).record("followup", a, kw)


MENU = "<menu>"     # the post's one menu, whatever its placeholder says


def find(view, key):
    """A control by its exact caption, by '~' and part of it, by position, or MENU."""
    if isinstance(key, int):
        return view.children[key] if len(view.children) > key else None
    items = list(view.children)
    if key == MENU:
        menus = [x for x in items if isinstance(x, discord.ui.Select)]
        return menus[0] if len(menus) == 1 else None
    exact = [x for x in items if caption(x) == key]
    if len(exact) > 1:
        raise ValueError(f"two controls captioned {key!r}")
    if exact:
        return exact[0]
    if key.startswith("~Edit ") and hasattr(view, "kinds"):
        matches = [x for x in items if re.fullmatch(r"[0-9]+\. " + re.escape(key[1:]), caption(x))]
    elif key == "~Next" and hasattr(view, "kinds"):
        matches = [x for x in items if view.kinds.get(x) == "next" and caption(x).startswith("Next: ")]
    elif key.startswith("~"):
        return next((x for x in items if key[1:] in caption(x)), None)
    else:
        return None
    if len(matches) > 1:
        raise ValueError(f"ambiguous step control {key!r}")
    if matches:
        return matches[0]
    return None


def caption(item):
    d = item.to_component_dict()
    return d.get("label") or d.get("placeholder") or d.get("text") or ""


class Posts:
    def __init__(self):
        self.views = []

    def get(self, key, required=True):
        for v, msg in reversed(self.views):
            if isinstance(v, discord.ui.Modal):
                continue
            item = find(v, key)
            if item is not None:
                return v, msg, item
        if required:
            raise Missing(f"control {key} unavailable")

    def has(self, key):
        return bool(self.get(key, False))

    def private(self):
        """Only the private posts of the step, for a control shown both on a public post and in a private copy."""
        posts = Posts()
        posts.views = [(v, msg) for v, msg in self.views if msg is not None and msg.flags.ephemeral]
        return posts

    def form(self):
        for v, msg in self.views:
            if isinstance(v, discord.ui.Modal):
                return v, msg
        raise Missing("form unavailable")


class Queue(SeqRandom):
    def __init__(self, values, trace):
        super().__init__([*values, *([1] * 80)])
        self.trace = trace

    def randint(self, a, b):
        value = super().randint(a, b)
        self.trace.append([a, b, value])
        return value


async def offline_bot(uri):
    if host:
        return host.client
    bot = GameBot(uri)
    bot._connection.user = SimpleNamespace(id=APPLICATION)
    bot.login = bot.connect = bot.http.request = AsyncMock(side_effect=RuntimeError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    await bot.setup_hook()
    bot.tree.sync.assert_awaited_once_with()
    bot.http.request.assert_not_awaited()
    return bot


class Game:
    def __init__(self, bot, db, fixtures, standard, zh, write):
        self.bot, self.db, self.write = bot, db, write
        self.standard, self.lang = standard, "en"
        self.ch = HERE
        self.fixtures = dict(fixtures)
        self.players = {k: (v,) for k, v in USERS.items()}
        self.ids = discord_ids()
        self.by_id = {}
        self.later_by = 0
        # Discord owns posted views. Keep them alive for the bot's weak lookups even
        # when a script discards the Posts result before the next interaction.
        self.live = []
        self.n = 0

    def uid(self, actor):
        return self.players[actor][0] if actor in self.players else actor

    def room(self, cid):
        """A channel the bot can post in and whose posts it can edit later, as Discord's channel object does."""
        async def send(*args, **kw):
            if host:
                host.sending()
            return self.r.Message(self, channel=cid).record("channel", args, kw)

        def partial(message_id):
            msg = self.by_id.get(int(message_id))
            if msg is None or msg.flags.ephemeral:
                raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Message")
            return msg
        return SimpleNamespace(id=cid, type=discord.ChannelType.text, guild_id=GUILD, parent_id=None,
                               send=send, get_partial_message=partial)

    def record(self, data, view=None, msg=None):
        self.line["messages"].append(data)
        if view:
            self.live.append(view)
            self.posts.views.append((view, msg))

    async def act(self, who, label, callback, feed=(), msg=None, **inputs):
        global instant
        self.n += 1
        instant = epoch + dt.timedelta(seconds=self.n + self.later_by)
        self.posts = Posts()
        self.line = dict(step=self.n, actor=who, action=label, inputs=inputs, messages=[])
        i = interaction(self.uid(who), self.ch, next(self.ids), msg)
        self.pressed = i    # read by tools/proof/play.py (a deliberate selection), never written to the tape
        i.client = self.bot
        i.channel = self.room(self.ch)
        i.original = msg
        i.response, i.followup = Response(self, i), Followup(self)

        async def edit(**kw):
            # The acknowledgement alone allocates no visible post. A first
            # followup already creates its own Message in Followup.send.
            if hasattr(i, "reserved_private"):
                i.original = Message(self, i.reserved_private)
                del i.reserved_private
            return i.original.record("edit_original", (), kw)

        async def original():
            return i.original
        i.edit_original_response, i.original_response = edit, original
        self.line["dice"] = []
        game_dice.set_rng(Queue(feed, self.line["dice"]))
        try:
            await callback(i)
        except Exception as exc:
            self.line["exception"] = dict(type=type(exc).__name__, message=str(exc))
            raise
        finally:
            self.write(self.line)
        return self.posts

    async def press(self, posts, key, who=P, value=None, feed=()):
        button = posts.get(key)
        item = button[2]
        if getattr(item, "disabled", False):
            raise Missing(f"control {key} disabled")
        return await self.click(button, key, who, value, feed)

    async def restart(self, old=None, key="form", who=P, **kw):
        if host:
            uri = await host.restart(self)
        else:
            uri = self.bot.db_path
            await self.bot.close()
        # Scripts keep the dead posts for presses. The new client must not reach their old views.
        self.live.clear()
        self.bot = await offline_bot(uri)
        if old is not None:
            return await self.dead(old, key, who, True, fresh=True, **kw)

        async def ready(i):
            await self.bot.on_ready()
        return await self.act("bot", "restart", ready)


SheetGame = Game
