"""One write lock with a private savepoint for each nested writer."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from itertools import count
from typing import Iterator, List
from uuid import uuid4

from engine.storage import builds


_names = count()
_owners = ContextVar("transaction_owners", default=())


class _Abort(BaseException):
    """Cross optional writers' except Exception handlers until the owning block."""


class _Owner:
    failure = None
    history = None

    def __init__(self, raw):
        self.raw = raw

    def check(self):
        if self.failure is not None:
            raise _Abort() from self.failure
        if not self.raw.in_transaction:
            raise RuntimeError("Transaction ended inside a writer")


class Shared:
    """The connection inside one_tx: BEGIN, commit and rollback act on savepoints of the one transaction."""

    _local = ("_conn", "_open", "_discard")

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._open: List[str] = []
        self._discard = False

    def __setattr__(self, name, value):
        # Request marks belong to the original handle, even across savepoints.
        if name in self._local or not isinstance(self._conn, Shared):
            object.__setattr__(self, name, value)
        else:
            setattr(self._conn, name, value)

    def __delattr__(self, name):
        if name in self._local or not isinstance(self._conn, Shared):
            object.__delattr__(self, name)
        else:
            delattr(self._conn, name)

    def _require_transaction(self):
        if isinstance(self._conn, Shared):
            self._conn._require_transaction()
        elif not self._conn.in_transaction:
            raise RuntimeError("Transaction ended inside a writer")

    def discard(self) -> None:
        """On normal exit undo this block too, e.g. when an edit turns out to be a no-op."""
        self._discard = True

    @property
    def in_transaction(self) -> bool:
        return bool(self._open)

    def execute(self, sql: str, *args):
        self._require_transaction()
        if sql.lstrip()[:5].upper() == "BEGIN":
            name = f"legacy_{next(_names)}"
            self._open.append(name)
            return self._conn.execute(f"SAVEPOINT {name}")
        return self._conn.execute(sql, *args)

    def cursor(self, *args, **kwargs):
        self._require_transaction()
        return self._conn.cursor(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        self._require_transaction()
        return self._conn.executemany(*args, **kwargs)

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


def history_request(conn):
    """One identity across nested writers, including writers using the raw connection."""
    while isinstance(conn, Shared):
        conn = conn._conn
    for owner in _owners.get():
        if owner.raw is conn:
            if owner.history is None:
                owner.history = "history:" + uuid4().hex
            return owner.history
    return None


@contextmanager
def one_tx(conn: sqlite3.Connection, dry: bool = False) -> Iterator[Shared]:
    """Join a caller with a savepoint. A dry run starts deferred and always rolls back."""
    if isinstance(conn, Shared):
        conn._require_transaction()
    raw = conn
    while isinstance(raw, Shared):
        raw = raw._conn
    if getattr(raw, "autocommit", None) is True:
        raise ValueError("one_tx requires SQLite transaction control, not autocommit=True")

    owners = _owners.get()
    owner = next((item for item in owners if item.raw is raw), None)
    if owner:
        owner.check()
    nested = raw.in_transaction
    name = f"writer_{next(_names)}"
    tx = Shared(conn)
    token = None
    if owner is None:
        owner = _Owner(raw)
        token = _owners.set((*owners, owner))
    try:
        raw.execute(f"SAVEPOINT {name}" if nested else "BEGIN" if dry else "BEGIN IMMEDIATE")
        try:
            press = builds.current.get() if not nested and not dry else None
            if press:
                press.before(tx)
            yield tx
            owner.check()
            if press and not tx._discard:
                fresh = press.outcome(tx)
        except BaseException as error:
            if nested and owner.failure is None and raw.in_transaction:
                try:
                    raw.execute(f"ROLLBACK TO {name}")
                    raw.execute(f"RELEASE {name}")
                except BaseException as cleanup:
                    raise error from cleanup
                else:
                    # Only a clean undo lets an enclosing writer recover.
                    name = None
            raise
        if nested:
            if dry or tx._discard:
                raw.execute(f"ROLLBACK TO {name}")
            raw.execute(f"RELEASE {name}")
        elif dry or tx._discard:
            raw.rollback()
        else:
            raw.commit()
            if press:
                press.committed(fresh)
    except BaseException as error:
        if nested and name is None:
            raise
        if owner.failure is None:
            owner.failure = error
        if token is None:
            raise _Abort() from owner.failure
        if raw.in_transaction:
            try:
                raw.rollback()
            except BaseException as cleanup:
                raise owner.failure from cleanup
        raise owner.failure
    finally:
        if token is not None:
            owner.raw = None
            _owners.reset(token)


__all__ = ["Shared", "history_request", "one_tx"]
