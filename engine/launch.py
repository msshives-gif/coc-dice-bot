"""Checks shared by launchers. Safe to import before settings or Discord."""
from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import logging
import os
import re
import traceback
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import Lock
from typing import Iterator, NamedTuple

from engine.game import Game


class ReservedNames(NamedTuple):
    env_file: str
    data_dir: str
    env_prefix: str
    first_migration: str
    packages: tuple[str, ...] = ("cocbot", "apps.discord_bot")


RESERVED = ReservedNames(".env", "data", "COC_", "001_coc.sql")
RETIRED_MIGRATION = "001_core_schema.sql"

_lock = Lock()
_owner: Game | None = None
_offered: Game | None = None
_game: Game | None = None
_universal = False
_here: ContextVar[Game | None] = ContextVar("request_game", default=None)
_network_attempted = False
_proof_resets = []


def register_proof_reset(reset):
    _proof_resets.append(reset)
    return reset


def safe_trace(exc):
    # Do not format exception arguments, source lines, locals or chained parser
    # errors. Any of them can contain the credential that caused the failure.
    frames = [(frame.f_code.co_filename, line, frame.f_code.co_name, "")
              for frame, line in traceback.walk_tb(exc.__traceback__)]
    return "\nTraceback (most recent call last):\n" + "".join(traceback.format_list(frames)) + type(exc).__name__


def network_attempted() -> None:
    global _network_attempted
    _network_attempted = True  # Permanent, even on failure or after close.


def reset_for_offline_proof() -> None:
    """Allow a fresh universal startup only in a never-networked proof process."""
    if not _universal or _network_attempted or peek() is not None:
        raise RuntimeError("Proof reset requires an offline universal process outside a game.")
    for reset in _proof_resets:
        reset()


class NoGame(RuntimeError):
    """A universal request reached game code before it was routed."""


def universal() -> None:
    """Call before importing game packages. A universal process has no default game."""
    global _universal
    with _lock:
        if _game is not None or _offered is not None:
            raise RuntimeError("Enable universal mode before choosing or offering a game.")
        _universal = True


@contextmanager
def using(game: Game) -> Iterator[None]:
    """Keep a request and the work it starts in the same game.

    Never hold using() across a yield. A generator sets the game in its caller's
    context, and an abandoned async generator can leave it set there.
    Tasks, asyncio.to_thread, call_soon and call_later carry the game.
    loop.run_in_executor and raw threads do not. Capture it on the loop and pass it in.
    """
    # The forwarding object reports the current game's __class__.
    if not issubclass(type(game), Game):
        raise TypeError(f"using() needs a game description, got {type(game).__name__}.")
    if _game is not None and game is not _game:
        raise RuntimeError(f"Cannot use {game.key} when {_game.key} is already chosen.")
    active = _here.get()
    if active is not None and active is not game:
        raise RuntimeError("Cannot switch games within a request.")
    token = _here.set(game)
    try:
        yield
    finally:
        _here.reset(token)


class WorkerBusy(Exception):
    """No worker took the job before its queue deadline."""


WORKER_WAIT = 5
WORKERS_PER_GAME = 2
_workers: dict[str, ThreadPoolExecutor] = {}


async def blocking(function, /, *args, **kwargs):
    """A cancelled caller leaves its running job occupying its own game's slot."""
    if not _universal:
        return await asyncio.to_thread(function, *args, **kwargs)
    key = current().key
    if key not in _workers:
        _workers[key] = ThreadPoolExecutor(WORKERS_PER_GAME, thread_name_prefix=key)
    context = copy_context()
    job = _workers[key].submit(context.run, function, *args, **kwargs)
    expired = False

    def expire():
        nonlocal expired
        # Cancellation is atomic with the worker taking the job. A running
        # call keeps its own time limit and slot, even if its caller leaves.
        expired = job.cancel()

    timer = asyncio.get_running_loop().call_later(WORKER_WAIT, expire)
    try:
        return await asyncio.wrap_future(job)
    except asyncio.CancelledError:
        if expired:
            raise WorkerBusy from None
        raise
    finally:
        timer.cancel()


async def between_items():
    if _universal:
        await asyncio.sleep(0)


def peek() -> Game | None:
    """For diagnostics on the loop, without promoting an offer or requiring a game."""
    game = _here.get()
    return game if game is not None else _game


class GameKey(logging.Filter):
    """Tag records on the emitting thread, including diagnostics outside a game."""

    def filter(self, record):
        if not hasattr(record, "game"):
            game = peek()
            record.game = game.key if game is not None else "-"
        return True


def raise_if_fatal(error: BaseException) -> None:
    """A startup refusal can wrap an import or parser failure, even with 'from None'."""
    seen = set()
    while error is not None and id(error) not in seen:
        if isinstance(error, (MemoryError, RecursionError)):
            raise error
        seen.add(id(error))
        error = error.__cause__ or error.__context__


class _RequestLogger(logging.LoggerAdapter):
    def _target(self) -> logging.Logger:
        # Even a bound method can travel to an executor with no request.
        game = peek()
        if game is not None:
            try:
                name = game.logger_name(self.logger.name)
                if isinstance(name, str) and name and name != self.logger.name:
                    return logging.getLogger(name)
            except (Exception, SystemExit) as exc:
                raise_if_fatal(exc)  # A broken startup declaration still needs a diagnostic.
        return self.logger

    def isEnabledFor(self, level):
        return self._target().isEnabledFor(level)

    def getEffectiveLevel(self):
        return self._target().getEffectiveLevel()

    def log(self, level, msg, *args, stacklevel=1, **kwargs):
        try:
            # Only a process-wide cutoff is safe before resolving the mapped name.
            if self.logger.manager.disable >= level:
                return
            target = self._target()
            if target.isEnabledFor(level):
                target.log(level, msg, *args, stacklevel=stacklevel + 1, **kwargs)
        except (Exception, SystemExit) as exc:
            raise_if_fatal(exc)  # A failed sink must not break the request.


def logger(module: str) -> logging.Logger | logging.LoggerAdapter:
    if _universal:
        return _RequestLogger(logging.getLogger(module), {})
    return logging.getLogger(current().logger_name(module))


def reserve_first_install(game: Game) -> None:
    """Bind the reserved names to one description. Copying its fields grants no privileges."""
    global _owner
    with _lock:
        names = ReservedNames(game.env_file, game.data_dir, game.env_prefix, game.first_migration)
        if not game.first_install or names != RESERVED or (_owner is not None and game is not _owner):
            raise SystemExit(f"{game.title} cannot claim the first installation.")
        _owner = game


def _check_installation(game: Game) -> None:
    if game.first_install:
        if game is not _owner:
            raise SystemExit(f"{game.title} cannot claim the first installation.")
    elif not re.fullmatch(r"[\w.-]+", game.first_migration) or game.first_migration.endswith("."):
        raise SystemExit(f"{game.title} needs a plain first migration filename.")
    elif game.first_migration.casefold() in (RESERVED.first_migration.casefold(), RETIRED_MIGRATION):
        raise SystemExit(f"{game.title} needs a distinct first migration filename.")
    elif game.env_prefix.casefold() == RESERVED.env_prefix.casefold():
        raise SystemExit(f"{game.title} needs its own settings prefix.")


def choose(game: Game) -> None:
    """An explicit choice wins over an unread package offer."""
    global _game
    with _lock:
        if _universal:
            raise RuntimeError("Universal mode has no default game. Use using(game) for a request.")
        if _game is not None and _game is not game:
            raise RuntimeError("Choose the game before importing texts, settings or commands.")
        _check_installation(game)
        if not game.first_install:
            for path, name in game.targets():
                module = name.partition(":")[0]
                if any(module == p or module.startswith(p + ".") for p in RESERVED.packages):
                    raise SystemExit(f"{game.title} field {path} = {name!r} names a first-installation package.")
        _game = game


def offer(game: Game) -> None:
    """Importing a package must leave a launcher free to choose until the first read."""
    global _offered
    with _lock:
        if not game.first_install:
            raise SystemExit(f"{game.title} must call choose(game). Only the first installation may offer a game.")
        _check_installation(game)
        if not _universal and _game is None:
            _offered = game


def current() -> Game:
    global _game
    game = _here.get()
    if game is not None:
        return game
    # Once chosen or promoted, the process game cannot change.
    if _game is not None:
        return _game
    with _lock:
        if _universal:
            raise NoGame("No game selected for this request.")
        if _game is None:
            if _offered is None:
                raise SystemExit("No game chosen. Call choose(game) before importing texts, settings or commands.")
            _game = _offered
        return _game


def os_path(path: Path) -> Path:
    """The file the operating system will open: Windows drops the trailing dots and spaces of each name
    ("game.sqlite3." is "game.sqlite3")."""
    if os.name != "nt":
        return path
    return Path(*(p if p in (".", "..") or not p.rstrip(" .") else p.rstrip(" .") for p in path.parts))


def same_file(path: Path, live: Path) -> bool:
    """Also catch links and a default database that hasn't been created yet."""
    path, live = os_path(path), os_path(live)
    if path.resolve() == live.resolve():
        return True
    try:
        return path.samefile(live)
    except FileNotFoundError:
        return False


def names_original(path: Path, original: Path) -> bool:
    path = os_path(path)
    return (path.name.casefold() == original.name.casefold()
            or path.resolve().name.casefold() == original.name.casefold())


def valid_id(value: str) -> bool:
    return bool(re.fullmatch(r"[1-9][0-9]{0,19}", value))


def token_bot_id(token: str) -> str | None:
    """The bot's user ID a token's first part encodes (the decimal ID in base64); None for a token not of that shape,
    which the bot's own check after logging in still covers. Neither the token nor any part of it is kept or shown."""
    head = token.strip().split(".")[0].replace("-", "+").replace("_", "/")
    try:
        decoded = base64.b64decode(head + "=" * (-len(head) % 4), validate=True).decode("ascii")
    except (ValueError, UnicodeDecodeError):
        return None
    return decoded if valid_id(decoded) else None
