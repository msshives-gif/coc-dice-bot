"""Install the offline harness before loading any code from the selected checkout. The game adapter opens it."""
import json
import datetime as dt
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


def shared_clock(state):
    """Install before engine imports bind function defaults."""
    state.clock_table = lambda: None

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            table = state.clock_table()
            now = table.instant if table is not None else epoch
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    epoch = Clock.fromtimestamp(EPOCH, dt.timezone.utc)
    dt.datetime = Clock
    time.time = lambda: Clock.now(dt.timezone.utc).timestamp()
    time.time_ns = lambda: int(time.time() * 10**9)


def open_trees(root, games, host):
    """One installation and connection watch. Only the host advances the stepping pointer."""
    from engine import launch
    global r
    if r is not None or not launch._universal and set(games) != {launch.current().key}:
        raise RuntimeError("expected a fresh proof process for the requested games")
    os.chdir(root)
    tables = {}
    connect = sqlite3.connect
    writes = {sqlite3.SQLITE_INSERT: "insert", sqlite3.SQLITE_UPDATE: "update", sqlite3.SQLITE_DELETE: "delete"}

    def table_for(owner):
        # A restart runs ready tasks for every game. Only game-free gateway
        # work follows the step that triggered it.
        return tables.get(owner.key) if owner else host.stepping

    host.args.clock_table = lambda: table_for(launch.peek())

    def watched(database, *args, **kwargs):
        owner = launch.peek()
        table = table_for(owner)
        record, trace = host.opened(database, owner)
        db = host.watch.open(connect, database, *args, **kwargs)
        if trace:
            db.set_trace_callback(trace)
        if table and hasattr(table, "strftime"):
            db.create_function("strftime", -1, table.strftime)
            db.create_function("julianday", 1, lambda v: table.formatter.execute(
                "select julianday(?)", (table.instant.isoformat() if v == "now" else v,)).fetchone()[0])

        def watch(op, name, column, schema, trigger):
            # ALTER TABLE and DETACH name their schema first; ALTER puts a column in the schema slot.
            if op in (sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_DETACH):
                schema = name
            if op == sqlite3.SQLITE_ATTACH and not db.deserializing or schema not in (None, "main", "temp"):
                host.watch.fail("SQLite ATTACH" if op == sqlite3.SQLITE_ATTACH else f"foreign SQLite schema {schema}")
                return sqlite3.SQLITE_DENY
            if op == sqlite3.SQLITE_READ and host.pending:
                host.watch.access()
            if op in writes:
                if table:
                    table.dirty.add(name)
                host.written(record, name, writes[op])
            return sqlite3.SQLITE_OK

        db.observe = watch
        db.set_authorizer(None)
        return db

    def inject(table):
        table.host, table.key, table.dirty = host, key, set()
        tables[key] = table

    sqlite3.connect = watched
    for key, adapter in games.items():
        with launch.using(host.descriptions[key]):
            adapter.open_tree(root, inject)
    r = next(iter(tables.values()))  # portable uses only the checkout's spellings
    return tables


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


def shift_rolls(db):
    """These shifts run on the template, before the scenario makes any rolls."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='roll_counter'").fetchone():
        start, = db.execute("SELECT seq FROM sqlite_sequence WHERE name='tests'").fetchone()
        db.execute("UPDATE roll_counter SET public_number=?, last_test=?", (start, start))
