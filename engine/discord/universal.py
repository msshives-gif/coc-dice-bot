"""Sequential game startup and independent ready tasks for a shared offline client."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import traceback
from typing import Protocol

from engine import config, launch
from engine.discord import bot, command_sets
from engine.game import Game, TargetError
from engine.storage import connection, migrate

log = launch.logger(__name__)
_attempted = False


class Installation(Protocol):
    settings: str

    def content_files(self, settings: config.Settings) -> Iterable[Path]: ...


@dataclass
class _Prepared:
    game: Game
    path: str
    dead_press: Callable | None
    content: tuple[Path, ...]


def _applied(path: str, progress: bot.Startup) -> str:
    # A batch may already have committed even when bootstrap did not return.
    if progress.applied is not None:
        return ", ".join(progress.applied) or "none"
    if progress.before is None:
        return "none"
    try:
        added = bot.ledger(path) - progress.before
        if not added:
            return "none"
        return ", ".join(m.name for m in migrate.discover() if m.version in added) or "unknown"
    except (Exception, SystemExit) as exc:
        launch.raise_if_fatal(exc)
        return "could not verify the migration ledger"


def _trace(exc):
    # Do not format exception arguments, source lines, locals or chained parser
    # errors. Any of them can contain the credential that caused the failure.
    frames = [(frame.f_code.co_filename, line, frame.f_code.co_name, "")
              for frame, line in traceback.walk_tb(exc.__traceback__)]
    return "\nTraceback (most recent call last):\n" + "".join(traceback.format_list(frames)) + type(exc).__name__


def _diagnostic(step, exc, *, ready_key=None):
    kind = type(exc).__name__
    if isinstance(exc, TargetError):
        kind = "SystemExit"
        step_detail = f"field {exc.field}"
        if exc.__context__ is not None:
            exc = exc.__context__
            step_detail += f" ({type(exc).__name__})"
    else:
        step_detail = ""
    who = f" for {ready_key}" if ready_key else ""
    reason = f"{step} failed{who} ({kind})"
    if step_detail:
        reason += f": {step_detail}"
    if isinstance(exc, (config.ConfigurationError, SystemExit)):
        return f"{reason}: {exc}", ""
    if isinstance(exc, sqlite3.Error) and getattr(exc, "sqlite_errorcode", None) in (
            sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        reason += ": database is locked"
    return reason, _trace(exc)


class UniversalBot(bot.DiscordBot):
    def __init__(self):
        super().__init__()
        self.started: dict[str, Game] = {}
        self.failed: dict[str, str] = {}
        self.game_commands: dict[str, command_sets.GameCommands] = {}
        self.ready_tasks: dict[str, asyncio.Task] = {}
        self._prepared: dict[str, _Prepared] = {}
        self._checked = False

    async def login(self, token: str) -> None:
        raise RuntimeError("The universal bot does not connect before stage 7.")

    def is_started(self, key: str) -> bool:
        """Only fully built games may receive requests, even after partial registration."""
        return key in self.started

    def projection(self, keys: Iterable[str]) -> command_sets.Projection:
        return command_sets.project(self, keys)

    def _selected(self) -> _Prepared:
        key = launch.current().key
        if not self.is_started(key):
            raise RuntimeError(f"Game {key} did not start.")
        return self._prepared[key]

    @property
    def db_path(self) -> str:
        return self._selected().path

    @property
    def dead_press(self):
        return self._selected().dead_press

    def _fail(self, key, game, progress, exc, path=None):
        launch.raise_if_fatal(exc)
        reason, trace = _diagnostic(progress.step, exc)
        # A command name or digit sequence can coincide with a setting. Keep
        # only this typed diagnostic separate from the paths and ledger below.
        public = ""
        if isinstance(exc, command_sets.CommandTooLarge):
            public, reason = reason, ""
        if path is not None:
            # A parser exception during bootstrap may carry no file name.
            if trace and progress.before is not None and progress.applied is None and self._prepared[key].content:
                reason += ". Content inputs: " + ", ".join(map(str, self._prepared[key].content))
            reason += f". Database: {path}. Migrations applied: {_applied(path, progress)}"
        self.failed[key] = public + config.startup_message(reason)
        log.error("%s switched off. %s%s", game.title if game else key, self.failed[key], trace, extra={"game": key})

    def prepare(self, enabled: Mapping[str, Callable[[], Game]], *, bot_settings: Path,
                inventory: Mapping[str, Installation]) -> tuple[str, ...]:
        """Check declarations and settings once. Failed imports can leave registrations behind."""
        global _attempted
        if _attempted or not launch._universal:
            raise RuntimeError("Universal startup requires a fresh process.")
        _attempted = True
        # Reserve all declared settings before an import or validation can fail.
        root = config.repo_root()
        reserved = {key: root / item.settings for key, item in inventory.items()}
        for key, load in enabled.items():
            game = None
            progress = bot.Startup()
            try:
                description = load()
                if not issubclass(type(description), Game) or description.key != key:
                    raise ValueError("Wrong game description")
                game = description
                with launch.using(game):
                    handler = bot.prepare_game(universal=progress)
                    progress.step = "content paths"
                    settings = config.settings_for(game)
                    content = tuple(inventory[key].content_files(settings))
                    self._prepared[key] = _Prepared(game, str(settings.DB_PATH), handler, content)
            except (Exception, SystemExit) as exc:
                self._fail(key, game, progress, exc)

        try:
            config.check_distinct([item.game for item in self._prepared.values()], bot_settings=bot_settings,
                                  game_settings=reserved,
                                  content_files=[p for item in self._prepared.values() for p in item.content])
        except SystemExit as exc:
            launch.raise_if_fatal(exc)
            raise SystemExit(config.startup_message(str(exc))) from None
        self._checked = True
        return tuple(self._prepared)

    def open_games(self) -> None:
        """Finish startup on the same loop, only after the installation-wide check."""
        if not self._checked:
            raise RuntimeError("Check installation files once before opening databases.")
        self._checked = False
        try:
            for item in self._prepared.values():
                self._open(item)
        finally:
            connection.finish_inspection()
        log.info("Started: %s. Failed: %s.", ", ".join(self.started) or "none", ", ".join(self.failed) or "none")

    def _open(self, item):
        game = item.game
        progress = bot.Startup()
        with launch.using(game):
            try:
                # Optional missing inputs can be skipped silently by a loader.
                progress.step = "content paths"
                for path in item.content:
                    if not path.exists():
                        log.warning("%s", config.startup_message(f"Missing content file: {path}"))
                self.game_commands[game.key] = bot.open_game(self, item.path, universal=progress)
                self.started[game.key] = game
            except (Exception, SystemExit) as exc:
                self._fail(game.key, game, progress, exc, item.path)

    async def _game_ready(self, key):
        try:
            await bot.after_ready(self)
        except (Exception, SystemExit) as exc:
            launch.raise_if_fatal(exc)
            reason, trace = _diagnostic("Ready work", exc, ready_key=key)
            log.error("%s%s", config.startup_message(reason), trace)

    async def on_ready(self) -> None:
        self.keep_gateway()
        for key, game in self.started.items():
            with launch.using(game):
                previous = self.ready_tasks.get(key)
                if previous is not None and not previous.done():
                    log.info("Skipping READY for %s while previous ready work is running", key)
                    continue
                self.ready_tasks[key] = asyncio.create_task(self._game_ready(key))
