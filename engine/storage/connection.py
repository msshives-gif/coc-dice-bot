from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Iterator, Optional, Union

from engine import launch
from engine.storage import builds
from engine.config import GAME, database_path, settings
from engine.game import resolve
from engine.text.i18n import utc_epoch

PathLike = Union[str, Path]


class _GameConnection(sqlite3.Connection):
    """Keep the opening identity on the handle, through transaction wrappers."""

    identity: tuple[str, Path]


def _open(path: str, *, mode: str | None = None, timeout: float = 10) -> sqlite3.Connection:
    filename = Path(path).as_uri() + "?mode=" + mode if mode else path
    conn = sqlite3.connect(filename, uri=bool(mode), timeout=timeout, factory=_GameConnection)
    conn.identity = (GAME.key, Path(path))
    return conn


def install_functions(conn: sqlite3.Connection, path=None) -> None:
    from engine.storage.one_tx import history_request
    conn.create_function("history_request", 0, lambda: history_request(conn))
    conn.create_function("utc_epoch", 1, utc_epoch, deterministic=True)
    for installer in GAME.schema.functions:
        resolve(installer)(conn, path)


def connect_read_only(path: Path) -> sqlite3.Connection:
    """Inspect an existing file without creating it or installing game functions."""
    if launch._universal:
        return _open(database_path(str(path)), mode="ro", timeout=5)
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def connect_for_recovery(path: Path) -> sqlite3.Connection:
    """Let SQLite recover an interrupted write on first read, without creating a file."""
    if launch._universal:
        return _open(database_path(str(path)), mode="rw", timeout=5)
    return sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True)


def connect(db_path: Optional[PathLike] = None) -> sqlite3.Connection:
    """Open a SQLite connection with the project's standard settings.

    Every connection in the project should come from here so that foreign
    keys are enforced and rows are addressable by column name.
    ``":memory:"`` is accepted for tests.
    """
    path = database_path(str(db_path) if db_path is not None else str(settings.DB_PATH))
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    # Modal openers need their first response immediately. After an acknowledgement a
    # short wait tolerates transient file locks without blocking the bot for ten seconds.
    press = builds.current.get()
    timeout = (0.5 if press.acknowledged else 0) if press else 10
    conn = _open(path, timeout=timeout) if launch._universal else sqlite3.connect(path, timeout=timeout)
    conn.row_factory = sqlite3.Row
    try:
        install_functions(conn, path)
        conn.execute("PRAGMA foreign_keys = ON;")
    except BaseException:
        conn.close()
        raise
    return conn


_borrowed = ContextVar("borrowed_connection", default=None)


def _identity(db_path):
    if not launch._universal:
        return str(db_path)
    path = settings.DB_PATH if db_path is None else db_path
    return GAME.key, Path(database_path(str(path)))


@contextmanager
def using_connection(db_path, conn):
    """Let synchronous helpers for this same database join a caller's unit of work."""
    identity = _identity(db_path)
    if launch._universal and getattr(conn, "identity", None) != identity:
        raise RuntimeError(f"{GAME.title}: Cannot lend a connection from another game or database.")
    loan = [identity, conn]
    token = _borrowed.set(loan)
    try:
        yield
    finally:
        loan.clear()  # A copied context can outlive the caller.
        _borrowed.reset(token)


@contextmanager
def get_conn(db_path: Optional[PathLike] = None) -> Iterator[sqlite3.Connection]:
    shared = _borrowed.get()
    if shared and shared[0] == _identity(db_path):
        yield shared[1]
        return
    conn = connect(db_path)
    try:
        yield conn
        if conn.in_transaction:
            raise RuntimeError("Closing a connection with an unfinished transaction")
    finally:
        conn.close()
