"""Shared test fixtures (stdlib only)."""
from __future__ import annotations

import os
import sqlite3
from typing import Iterable, List, Optional



_TEMPLATES: dict = {}


def _template() -> bytes:
    """The bytes of one really bootstrapped database, built once per test process.

    Building a database file from nothing costs about a third of a second (every migration, then
    the occupation catalogues), and most tests need one, so the suite builds one and hands each
    test its own copy. One is kept for each pair of catalogue files bootstrap would load (by path,
    size and time of change), because they decide what ends up in the database. Nothing is kept
    between test runs.
    """
    from cocbot.db.bootstrap import bootstrap
    from cocbot.db.connection import connect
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
    from cocbot.db.bootstrap import bootstrap
    from cocbot.db.connection import connect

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


class SeqRandom:
    """Deterministic stand-in for random.Random that returns queued values."""

    def __init__(self, values: Iterable[int]) -> None:
        self._values: List[int] = list(values)

    def randint(self, a: int, b: int) -> int:
        v = self._values.pop(0)
        assert a <= v <= b, f"queued {v} outside [{a}, {b}]"
        return v
