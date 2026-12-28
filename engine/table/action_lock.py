"""The journal lock and preview savepoint keep transaction control with the runner."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar

from engine.storage.connection import using_connection
from engine.storage.one_tx import Shared
from engine.table.journal import JournalError


class LostTransaction(JournalError):
    """SQLite discarded the action, including its write lock."""


def _require_lock(conn):
    if not conn.in_transaction:
        raise LostTransaction("The journal transaction ended inside the action")


class _Cursor(sqlite3.Cursor):
    # A cached statement can run without another call to the authorizer.
    def execute(self, *args):
        _require_lock(self.connection)
        return super().execute(*args)

    def executemany(self, *args):
        _require_lock(self.connection)
        return super().executemany(*args)


class _Locked(Shared):
    def _require_transaction(self):
        _require_lock(self._conn)

    def cursor(self):
        return self._conn.cursor(factory=_Cursor)

    def execute(self, sql, *args):
        _require_lock(self._conn)
        if sql.lstrip()[:5].upper() == "BEGIN":
            return super().execute(sql, *args)
        return self.cursor().execute(sql, *args)

    def executemany(self, *args):
        return self.cursor().executemany(*args)


_running = ContextVar("journal_running", default=False)


@contextmanager
def _guard(conn: sqlite3.Connection):
    """Keep transaction control with one_tx. Nested writers use SQLITE_SAVEPOINT."""
    def authorize(operation, *args):
        if operation == sqlite3.SQLITE_TRANSACTION or not conn.in_transaction:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(authorize)
    active = [_Locked(conn)]
    token = _running.set(active)
    try:
        yield active[0]
    finally:
        active.clear()
        _running.reset(token)
        conn.set_authorizer(None)


@contextmanager
def _preview(conn, path, request):
    # Keep this savepoint outside the game's stack of nested writers.
    conn.execute("SAVEPOINT journal_preview")
    try:
        inner = _Locked(conn)
        inner._preview_request = request
        with using_connection(path, inner):
            yield inner
            if getattr(inner, "_journal_failed", False):
                raise JournalError("A journal operation failed during preview")
    finally:
        _require_lock(conn)
        try:
            conn.execute("ROLLBACK TO journal_preview")
            conn.execute("RELEASE journal_preview")
        except sqlite3.DatabaseError as exc:
            raise LostTransaction("The preview savepoint was lost") from exc
