"""Sequential game startup and independent ready tasks for a shared client."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import partial
import logging
from pathlib import Path
import sqlite3
from typing import Protocol

import discord

from engine import config, instance, launch
from engine.discord import bot, bot_admin, command_sets, controls, game_free, publication, response_watch, routing
from engine.discord import merged, resolver
from engine.table import roster
from engine.game import Game, TargetError
from engine.storage import connection, migrate
from engine.storage.bot_store import BotStore
from engine.storage.generation import MARKER, valid_marker

log = launch.logger(__name__)
_attempted = False


@launch.register_proof_reset
def _reset_attempt():
    global _attempted
    _attempted = False


def _transport_log(record):
    """discord.py logs URLs, webhook tokens and request bodies, even on retries."""
    if launch._universal:
        # HTTP and webhook warnings both put the numeric delay last. Never
        # interpolate the original message, which can include an ID or URL.
        fmt, args = str(record.msg), record.args
        record.msg = "Discord HTTP transport event."
        if (record.levelno == logging.WARNING and "rate limit" in fmt.lower() and "%.2f" in fmt
                and isinstance(args, tuple) and len(args) == fmt.count("%s") + 1
                and type(args[-1]) in (int, float)):
            record.msg = f"Discord HTTP rate limit (429) for {args[-1]:.2f} seconds."
        record.args = ()
        record.exc_info = record.exc_text = record.stack_info = None
    return True


class Installation(Protocol):
    settings: str
    data: str
    data_files: tuple[str, ...]
    external_paths: tuple[str, ...]
    marker: str
    retired_children: tuple[tuple[str, str], ...]

    def content_files(self, settings: config.Settings) -> Iterable[Path]: ...


@dataclass
class _Prepared:
    game: Game
    path: str
    dead_press: Callable | None
    content: tuple[Path, ...]
    marker: str


def _check_store(store, bot_settings, inventory, descriptions, prepared):
    """Reserve defaults and overrides without importing any disabled game."""
    root = config.repo_root()
    values = config._universal_values or {}
    files = {bot_settings}
    sheets = set()
    for key, item in inventory.items():
        files.add(root / item.settings)
        locations = {(root / item.data, key.upper() + "_")}
        if game := descriptions.get(key):
            files.update((root / game.env_file, root / game.db_default))
            locations.add((root / game.data_dir, game.env_prefix))
            if settings := config._settings.get(key):
                files.add(settings.DB_PATH)
                sheets.add(settings.SHEETS_DIR)
        for data, prefix in locations:
            files.add(data)
            files.update(data / name for name in item.data_files)
            sheets.add(data / "sheets")
            if override := values.get(prefix + "DB_PATH"):
                files.add(Path(override))
            if override := values.get(prefix + "SHEETS_DIR"):
                sheets.add(Path(override))
            if override := values.get(prefix + "CONTENT_FILE", "").strip():
                files.add(data / override)
            for name in item.external_paths:
                if override := values.get(prefix + name, "").strip():
                    try:
                        files.add(Path(override).expanduser())
                    except RuntimeError:
                        raise SystemExit("Cannot verify a content path against the bot store.") from None
    for item in prepared:
        files.update(item.content)
    store.check_paths(files, sheets, config._SIDECARS)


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
    return reason, launch.safe_trace(exc)


class UniversalBot(bot.DiscordBot):
    tree_class = routing.UniversalTree

    def __init__(self, *, store: Path | None = None):
        super().__init__()
        for name in ("discord.http", "discord.webhook.async_", "discord.webhook.sync"):
            logging.getLogger(name).addFilter(_transport_log)
        # Long per-guild waits belong in the publication queue.
        self.http.max_ratelimit_timeout = 30.0
        self.store = BotStore(store) if store is not None else None
        self.markers: dict[str, str] = {}
        self.server_games: dict[str, frozenset[str]] = {}
        self.channel_games: dict[str, str] = {}
        self.server_default: dict[str, str] = {}
        self.published = {}
        self.known_roots = {}
        self.retired_children = {}
        self.previews = {}
        self.publisher = publication.Publisher(self)
        self.titles: dict[str, str] = {}
        self.database_paths: dict[str, str] = {}
        self.started: dict[str, Game] = {}
        self.failed: dict[str, str] = {}
        self.without_campaigns: set[str] = set()
        self.game_commands: dict[str, command_sets.GameCommands] = {}
        self.ready_tasks: dict[str, asyncio.Task] = {}
        self._prepared: dict[str, _Prepared] = {}
        self._checked = False
        self.before_databases = None
        self.autocomplete_left = 0

    async def login(self, token: str) -> None:
        launch.network_attempted()
        if not self._checked or not self._prepared:
            raise RuntimeError("No game started; the universal bot does not log in.")
        await super().login(token)

    async def setup_hook(self):
        expected = (config._universal_values or {}).get("BOT_APPLICATION_ID")
        if not self.user or str(self.user.id) != expected or str(self.application_id) != expected:
            log.error("Logged-in account or application differs from the configured application. Stopping before setup.")
            await self.close()
            raise SystemExit(instance.CONFIGURATION)
        log.info("Application identity verified.")
        if self.before_databases:
            self.before_databases()
        self.open_games()
        if not self.started:
            raise RuntimeError("No game started.")
        response_watch.watch_loop(self.is_closed)

    def check_inputs(self, validate):
        """Catch unreadable game inputs before login. Saved references still require bootstrap."""
        for key, item in list(self._prepared.items()):
            with launch.using(item.game):
                try:
                    validate(key, item.content)
                except (Exception, SystemExit) as exc:
                    self._fail(key, item.game, bot.Startup(step="content"), exc)
                    del self._prepared[key]
        return bool(self._prepared)

    def dispatch(self, event_name: str, /, *args, **kwargs) -> None:
        if (event_name != "interaction" or not args
                or getattr(args[0], "type", None) not in (
                    discord.InteractionType.component, discord.InteractionType.modal_submit)):
            return super().dispatch(event_name, *args, **kwargs)
        it = args[0]
        try:
            if bot_admin.is_button(it):
                response_watch.watch_response(it)
                return bot_admin.schedule(it)
            selected = routing.control(self, it)
            if not isinstance(selected, routing.Refusal):
                it.extras["routed_game"] = selected.key
                entry = "form" if it.type is discord.InteractionType.modal_submit else "control"
                with launch.using(selected), response_watch.running(entry):
                    return super().dispatch(event_name, *args, **kwargs)
        except (Exception, SystemExit) as exc:
            routing.failure(it, exc)
            selected = routing.Refusal("unrouted")
        kwargs.pop("_gateway", None)
        response_watch.watch_response(it)
        game_free.schedule(it, *selected)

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
        if isinstance(exc, (command_sets.CommandTooLarge, command_sets.ReservedName)):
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
        self.retired_children = {key: item.retired_children for key, item in inventory.items() if item.retired_children}
        descriptions = {}
        claims = {}
        for key, item in inventory.items():
            if valid_marker(item.marker):
                claims.setdefault(item.marker, []).append(key)
        self.markers = {marker: keys[0] for marker, keys in claims.items() if len(keys) == 1}
        for key, load in enabled.items():
            game = None
            progress = bot.Startup()
            try:
                progress.step = "game marker"
                marker = inventory[key].marker
                if not valid_marker(marker):
                    raise config.ConfigurationError(f"Illegal game marker for {key}.")
                if marker not in self.markers:
                    names = ", ".join(sorted(claims[marker]))
                    raise config.ConfigurationError(f"Duplicate game marker {marker} claimed by {names}.")
                progress.step = "description"
                description = load()
                if not issubclass(type(description), Game) or description.key != key:
                    raise ValueError("Wrong game description")
                game = description
                descriptions[key] = game
                if not game.campaign_gm_role:
                    self.without_campaigns.add(key)
                self.titles[key] = game.title
                with launch.using(game):
                    handler = bot.prepare_game(universal=progress)
                    progress.step = "content paths"
                    settings = config.settings_for(game)
                    content = tuple(inventory[key].content_files(settings))
                    self._prepared[key] = _Prepared(game, str(settings.DB_PATH), handler, content, marker)
            except (Exception, SystemExit) as exc:
                self._fail(key, game, progress, exc)

        try:
            if self.store:
                _check_store(self.store, bot_settings, inventory, descriptions, self._prepared.values())
            config.check_distinct([item.game for item in self._prepared.values()], bot_settings=bot_settings,
                                  bot_store=self.store.path if self.store else None,
                                  game_settings=reserved,
                                  content_files=[p for item in self._prepared.values() for p in item.content])
        except SystemExit as exc:
            launch.raise_if_fatal(exc)
            raise SystemExit(config.startup_message(str(exc))) from None
        self._admin_keys = tuple(enabled)
        self.admin_root = bot_admin.declaration(self, self._admin_keys)
        self._checked = True
        return tuple(self._prepared)

    def open_games(self) -> None:
        """Finish startup on the same loop, only after the installation-wide check."""
        if not self._checked:
            raise RuntimeError("Check installation files once before opening databases.")
        self._checked = False
        try:
            controls.declare_markers(self.markers)
            legacy = self._load_store() if self.store else None
            for item in self._prepared.values():
                self._open(item)
            merged.preflight(self)
            resolver.scan_links(self)
            roster.link_guard = partial(resolver.guard_link, self)
            if self.store:
                self._legacy(legacy)
        finally:
            connection.finish_inspection()
        log.info("Started: %s. Failed: %s.", ", ".join(self.started) or "none", ", ".join(self.failed) or "none")

    def _load_store(self):
        application = (config._universal_values or {}).get("BOT_APPLICATION_ID")
        self.publisher.application = application
        try:
            self.store.initialize()
            (self.server_games, self.channel_games, self.server_default, legacy,
             self.published, self.known_roots) = self.store.load(application)
            # Even the description import can fail. Keep /bot's choice labels
            # stable as well as the failed game's shared declarations.
            restored = False
            for key in self.failed.keys() - self.titles.keys():
                saved = self.known_roots.get(key)
                if isinstance(saved, dict):
                    self.titles[key] = saved["title"]
                    restored = True
            if restored:
                self.admin_root = bot_admin.declaration(self, self._admin_keys)
            return legacy
        except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
            launch.raise_if_fatal(exc)
            raise RuntimeError(f"Cannot open the bot store ({type(exc).__name__}).") from None

    def refresh_choices(self, change):
        guild, after = change.guild, change.after
        if after.games:
            self.server_games[guild] = after.games
        else:
            self.server_games.pop(guild, None)
        for channel in change.before.channels:
            self.channel_games.pop(channel, None)
        self.channel_games.update(after.channels)
        if after.default:
            self.server_default[guild] = after.default
        else:
            self.server_default.pop(guild, None)

    def _legacy(self, saved):
        key = (config._universal_values or {}).get("BOT_LEGACY_GAME")
        if key and not saved:
            if key not in self.started:
                log.warning("Ignoring legacy controls: the selected game is unavailable.")
                return
            with launch.using(self.started[key]):
                saved = self.store.record_legacy(self.publisher.application, key, controls.active.lineage)
        if saved:
            if key is not None and key != saved[0]:
                log.warning("Ignoring legacy controls: the configured game differs from the recorded game.")
            else:
                self._map_legacy(*saved)

    def _map_legacy(self, key, lineage):
        if self.is_started(key):
            with launch.using(self.started[key]):
                if controls.use_legacy(lineage):
                    self.markers[MARKER] = key
                    return
        name = config.startup_message(key) if key in self.markers.values() else "unknown game"
        log.warning("Ignoring legacy controls for %s: game unavailable or database lineage differs.", name)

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
                commands = bot.open_game(self, item.path, universal=progress, marker=item.marker)
                if "bot" in commands.roots:
                    raise command_sets.ReservedName("/bot is reserved for server settings")
                merged.register_join(commands, self.tree)
                routing.guard_autocomplete(commands)
                self.game_commands[game.key] = commands
                # Settings.DB_PATH is already folded and resolved during preparation.
                self.database_paths[game.key] = str(config.settings_for(game).DB_PATH)
                self.started[game.key] = game
            except (Exception, SystemExit) as exc:
                self._fail(game.key, game, progress, exc, item.path)

    @response_watch.measured("ready")
    async def _game_ready(self, key):
        try:
            await bot.after_ready(self)
        except (Exception, SystemExit) as exc:
            launch.raise_if_fatal(exc)
            reason, trace = _diagnostic("Ready work", exc, ready_key=key)
            log.error("%s%s", config.startup_message(reason), trace)

    async def on_ready(self) -> None:
        self.keep_gateway()
        if self.store:
            await self.publisher.ready()
            self.publisher.check_globals()
        for key, game in self.started.items():
            with launch.using(game):
                previous = self.ready_tasks.get(key)
                if previous is not None and not previous.done():
                    log.info("Skipping READY for %s while previous ready work is running", key)
                    continue
                self.ready_tasks[key] = asyncio.create_task(self._game_ready(key))
        log.info("Logged in as the universal client.")

    async def on_guild_join(self, guild):
        self.publisher.join(str(guild.id))

    async def on_guild_available(self, guild):
        await self.publisher.available(guild)

    async def on_guild_remove(self, guild):
        bot_admin.forget(self, str(guild.id))
        await self.publisher.remove(str(guild.id))

    async def close(self):
        await self.publisher.stop()
        await super().close()
