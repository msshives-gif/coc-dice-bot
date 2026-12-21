"""Several writers that each open their own transaction, written as one.

Most writers here follow one pattern: commit whatever is open, BEGIN IMMEDIATE, write, commit (or roll back and
raise). one_tx(conn) opens one transaction and hands out a connection on which that pattern nests: each BEGIN is a
savepoint, each commit releases it and each rollback goes back to it, so a writer's own refusal undoes only its own
writes, and nothing is committed until the whole block ends. An exception out of the block rolls everything back.
Used where the Luck spent on a roll and everything that follows from its new result must stand or fall together,
before any Discord call (apps/discord_bot/play/rolls/roll_views.py, LuckConfirmView), and where a bout question's answer and
the change it enters must (apps/discord_bot/play/sanity/sanity_loss_views.py, TypedLoss).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator, List


class Shared:
    """The connection inside one_tx: BEGIN, commit and rollback act on savepoints of the one transaction."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._open: List[str] = []
        self._n = 0

    @property
    def in_transaction(self) -> bool:
        return bool(self._open)

    def execute(self, sql: str, *args):
        if sql.lstrip()[:5].upper() == "BEGIN":
            self._n += 1
            name = f"fx14l_{self._n}"
            self._open.append(name)
            return self._conn.execute(f"SAVEPOINT {name}")
        return self._conn.execute(sql, *args)

    def commit(self) -> None:
        if self._open:
            self._conn.execute(f"RELEASE SAVEPOINT {self._open.pop()}")

    def rollback(self) -> None:
        if self._open:
            name = self._open.pop()
            self._conn.execute(f"ROLLBACK TO SAVEPOINT {name}")
            self._conn.execute(f"RELEASE SAVEPOINT {name}")

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb) -> bool:
        if kind is None:
            self.commit()
        else:
            self.rollback()
        return False

    def __getattr__(self, name: str):
        return getattr(self._conn, name)


@contextmanager
def one_tx(conn: sqlite3.Connection, dry: bool = False) -> Iterator[Shared]:
    """One BEGIN IMMEDIATE around the block; committed at its end (dry: always rolled back, a check that writes
    nothing)."""
    if isinstance(conn, Shared):            # already inside one: nest
        conn.execute("BEGIN")
        try:
            yield conn
        except BaseException:
            conn.rollback()
            raise
        if dry:
            conn.rollback()
        else:
            conn.commit()
        return
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield Shared(conn)
    except BaseException:
        conn.rollback()
        raise
    if dry:
        conn.rollback()
    else:
        conn.commit()


__all__ = ["Shared", "one_tx"]
