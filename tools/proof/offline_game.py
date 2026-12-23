"""Install the offline harness before loading any code from the selected checkout. The game adapter opens it."""
import json
import os
import sqlite3
import time

EPOCH = 1768478400


def clock():
    return r.instant.timestamp() if r is not None and hasattr(r, "instant") else EPOCH


r = None


def open_tree(root, game):
    """One checkout and one game per interpreter. The game's open_tree loads its harness under the fixed clock."""
    global r
    if r is not None:
        raise RuntimeError("one checkout per interpreter")
    os.chdir(root)
    time.time = clock
    time.time_ns = lambda: int(clock() * 10**9)
    r = game.open_tree(root, install)
    r.dirty = set()
    sqlite3.connect = timed_db
    return r


def install(harness):
    """The game's open_tree hands over its harness before running it, so the clock reads its instant from the start."""
    global r
    r = harness


def harness():
    return r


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
