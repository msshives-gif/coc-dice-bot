"""Install the offline harness before loading any code from the selected checkout."""
import datetime
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from unittest.mock import AsyncMock

import discord

HERE = Path(__file__).resolve().parent
EPOCH = 1768478400


def clock():
    return r.instant.timestamp() if r is not None and hasattr(r, "instant") else EPOCH


r = None


def open_tree(root):
    global r
    if r is not None:
        raise RuntimeError("one checkout per interpreter")
    os.chdir(root)
    sys.modules["dotenv"] = None
    for name in tuple(os.environ):
        if name.startswith("COC_") or name in ("DISCORD_TOKEN", "DISCORD_GUILD_ID"):
            del os.environ[name]
    time.time = clock
    time.time_ns = lambda: int(clock() * 10**9)
    spec = importlib.util.spec_from_file_location("offline_replay", HERE.parent / "replay/replay.py")
    r = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(r)
    # Duplicate names can trigger a member lookup during autocomplete.
    # Exercise the client's offline fallback without starting HTTP.
    r.GameBot.fetch_user = AsyncMock(side_effect=OSError("offline"))
    r.sheet_pdf = importlib.import_module("cocbot.export.sheet_pdf")
    r.sheet_pdf.fill = forbid_blank
    # A report includes the checkout's Git revision even on identical code.
    importlib.import_module("cocbot.bug_reports").bot_version = lambda root: "123456789abc"
    r.age = importlib.import_module("cocbot.characters.age")
    r.generation = importlib.import_module("cocbot.mechanics.generation")
    r.pulp_views = r.bot_module("pulp_creation_views")
    r.announcer = r.bot_module("announcer")
    r.i18n = importlib.import_module("engine.text.i18n")
    r.preferences = importlib.import_module("engine.text.preferences")
    r.neutral = importlib.import_module("engine.text.neutral")
    r.questions_store = importlib.import_module("cocbot.campaigns.questions")
    r.day = importlib.import_module("cocbot.campaigns.sanity_day")
    r.horrors = importlib.import_module("cocbot.campaigns.sanity_used")
    r.tough = importlib.import_module("cocbot.pulp.tough_guy")
    r.runs = importlib.import_module("cocbot.pulp.runs")
    r.rules = importlib.import_module("cocbot.campaigns.rules")
    r.conscious = importlib.import_module("cocbot.pulp.conscious")
    r.help = importlib.import_module("cocbot.campaigns.self_help")
    r.therapy = importlib.import_module("cocbot.pulp.psychoanalysis")
    r.dirty = set()
    sqlite3.connect = timed_db
    return r


def forbid_blank(*args, **kwargs):
    raise RuntimeError("offline proof does not open blank sheet files")


def portable(encoded):
    """Normalize both JSON spellings, including escaped Windows separators."""
    if r is not None:
        for root in r.roots:
            encoded = encoded.replace(json.dumps(root, ensure_ascii=False)[1:-1], "<source>")
    return encoded


def observe(op, table, column, database, trigger):
    if op in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
        r.dirty.add(table)
    return sqlite3.SQLITE_OK


def timed_db(*args, **kwargs):
    db = r.timed_db(*args, **kwargs)
    db.create_function("julianday", 1, lambda v: r.formatter.execute(
        "select julianday(?)", (r.instant.isoformat() if v == "now" else v,)).fetchone()[0])
    db.set_authorizer(observe)
    return db


async def registration():
    bot = r.GameBot(db_path=":memory:")
    bot.login = bot.connect = bot.http.request = AsyncMock(side_effect=RuntimeError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    try:
        await bot.setup_hook()
        bot.tree.sync.assert_awaited_once_with()
        return bot.tree
    finally:
        await bot.close()


def payload(tree):
    def identity(fn):
        return fn.__module__ + "." + fn.__qualname__

    def command(c):
        data = c.to_dict(tree)
        checks = [identity(fn) for fn in getattr(c, "checks", ())]
        for obj in (tree, c, getattr(c, "binding", None)):
            fn = getattr(obj, "interaction_check", None)
            if fn and not fn.__module__.startswith("discord."):
                checks.append(identity(fn))
        if checks:
            data["checks"] = checks
        data.update(dm_permission=not c.guild_only, default_member_permissions=(
            c.default_permissions.value if c.default_permissions is not None else None))
        if hasattr(c, "commands"):
            data["options"] = [command(child) for child in c.commands]
        return data
    return [command(c) for c in sorted(tree.get_commands(), key=lambda c: c.name)]
