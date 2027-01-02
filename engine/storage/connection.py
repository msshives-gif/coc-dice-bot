from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Iterator, Optional, Union

from engine import launch
from engine.storage import builds, requests
from engine.config import GAME, ConfigurationError, database_path, settings
from engine.game import resolve
from engine.text.i18n import utc_epoch

PathLike = Union[str, Path]


PLAY_WAIT = 2.25


def busy(error):
    if not launch._universal or not isinstance(error, sqlite3.OperationalError):
        return False
    code = getattr(error, "sqlite_errorcode", None)
    if code is None:  # Python 3.10
        return str(error).startswith(("database is locked", "database table is locked", "database is busy"))
    return code & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


class _GameConnection(sqlite3.Connection):
    """Keep the opening identity on the handle, through transaction wrappers."""

    identity: tuple[str, Path]

    def _pending(self):
        # A failed commit must never be counted as a save. Some callers use
        # the native connection context manager, which bypasses commit().
        if self.in_transaction and self.total_changes:
            return requests.current.get()

    def commit(self):
        request = self._pending()
        super().commit()
        if request:
            request.saved = True

    def __exit__(self, kind, value, tb):
        request = self._pending() if kind is None else None
        result = super().__exit__(kind, value, tb)
        if request:
            request.saved = True
        return result


def _open(path: str, *, mode: str | None = None, timeout: float = 10) -> sqlite3.Connection:
    if _inspection_finished and timeout > 0.5:
        timeout = PLAY_WAIT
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


_inspection = ContextVar("startup_inspection", default=None)
_inspection_finished = False


@launch.register_proof_reset
def _reset_inspection():
    global _inspection_finished
    _inspection_finished = False


def finish_inspection() -> None:
    """Permanently close the neighbour exception once startup leaves its database phase."""
    global _inspection_finished
    _inspection_finished = True


@contextmanager
def _startup_inspection():
    """Permit neighbour reads only for the synchronous before-open hook."""
    handles = []
    scope = [launch.current(), handles]
    token = _inspection.set(scope)
    try:
        yield
    finally:
        scope.clear()  # Revoke copied contexts too.
        _inspection.reset(token)
        for conn in handles:
            conn.close()


def check_neighbour(path: Path) -> Path:
    """Check before the caller reads even the file header."""
    if not launch._universal:
        return path
    scope = _inspection.get()
    if _inspection_finished or not scope or launch.current() is not scope[0]:
        raise RuntimeError("Neighbour inspection is only available before opening the database.")
    path = launch.os_path(path)
    target = path.resolve()
    if (path.is_symlink() or path.stat().st_nlink != 1 or target == settings.DB_PATH
            or target.parent not in (settings.DATA_DIR.resolve(), settings.DB_PATH.parent)):
        raise ConfigurationError(f"Only unlinked neighbouring files may be inspected: {path}")
    return target


def inspect_read_only(path: Path) -> sqlite3.Connection:
    """Startup inspection of a neighbouring file only. Never lent, never written."""
    if not launch._universal:
        return connect_read_only(path)
    target = check_neighbour(path)
    # Even mode=ro can create shared memory and a WAL. Immutable reads avoid
    # both but ignore pending writes, so never use one with outstanding frames.
    uri = target.as_uri() + "?mode=ro"
    with target.open("rb") as source:
        if source.read(20)[18:20] == b"\x02\x02":
            wal = Path(str(target) + "-wal")
            try:
                size = wal.stat().st_size
            except FileNotFoundError:
                size = 0
            except OSError:
                raise ConfigurationError(f"Cannot verify the neighbouring database's WAL: {wal}") from None
            if size:
                raise ConfigurationError(f"Checkpoint the neighbouring database before inspection: {target}")
            uri += "&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    _inspection.get()[1].append(conn)
    # The authorizer is the write barrier. Even read-only SQLite permits VACUUM INTO.
    conn.set_authorizer(lambda op, *_: sqlite3.SQLITE_OK if op in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ)
                        else sqlite3.SQLITE_DENY)
    return conn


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
    # A standalone game needs the same successful-commit signal for a control's receipt.
    conn = _open(path, timeout=timeout) if launch._universal or requests.current.get() else sqlite3.connect(path, timeout=timeout)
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
