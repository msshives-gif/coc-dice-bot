"""Discord startup and interaction dispatch for the chosen game."""
from __future__ import annotations

import logging
import sys

from contextlib import closing, nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from discord.state import ConnectionState

# Settings load the chosen texts before any Discord feature builds labels.
from engine import instance, launch
from engine.config import GAME, kit_bot_id, setting, settings
from engine.launch import between_items, current, logger, network_attempted
from engine.bootstrap import bootstrap
from engine.storage.connection import busy, get_conn
from engine.storage import connection, migrate
from engine.storage.generation import read_generation
from engine.game import resolve
from engine.text.i18n import render
from engine.discord import announcer, command_sets, controls, help, language, recovery, replies, report, response_watch, tasks

log = logger(__name__)


class _State(ConnectionState):
    def parse_interaction_create(self, data):
        # discord.py 2.7 normally dispatches to the view store *before* the bot.
        # Defer just these two branches until the database stamp has passed.
        kind = data.get("type") if isinstance(data, dict) else None
        if type(kind) is int and kind in (1, 2, 4):
            super().parse_interaction_create(data)
            return
        if type(kind) is not int or kind not in (3, 5):
            log.warning("Ignoring unknown interaction type")
            return
        try:
            self.dispatch("interaction", discord.Interaction(data=data, state=self), _gateway=True)
        except Exception:
            # Never retry a component via the library parser. It bypasses admission.
            log.exception("Failed to process a gateway control")


class DiscordBot(commands.Bot):
    tree_class = announcer.Tree

    def _get_state(self, **options):
        return _State(dispatch=self.dispatch, handlers=self._handlers, hooks=self._hooks, http=self.http, **options)

    def __init__(self, *, separate=False, db_path=None) -> None:
        intents = discord.Intents.default()
        # Public posts opt in per recipient. Everything else stays silent.
        super().__init__(tree_cls=self.tree_class, command_prefix=commands.when_mentioned, intents=intents,
                         http_trace=response_watch.http_trace(),
                         activity=discord.Game(render("kit_activity")) if separate and kit_bot_id() is not None else None,
                         allowed_mentions=discord.AllowedMentions.none())
        if separate:
            self.db_path = str(db_path or settings.DB_PATH)
        self.started_at = discord.utils.utcnow()     # posts made before this are a restart's
        self._dns = None
        self._owns_connector = False

    async def connect(self, *, reconnect=True):
        network_attempted()
        await super().connect(reconnect=reconnect)

    async def login(self, token: str) -> None:
        network_attempted()
        # The constructor runs outside the loop. By setup_hook the HTTP session already exists.
        if self.http.connector is discord.utils.MISSING:
            self._owns_connector = True
            try:
                from engine.discord import dns  # guard even the aiohttp resolver base class
                self._dns = await dns.install(self.http)
            except Exception:
                response_watch.background_log(log.warning, "HTTP DNS refresh unavailable, using discord.py's default connector")
        await super().login(token)

    async def close(self) -> None:
        try:
            await super().close()
        finally:
            # HTTPClient.clear resets the session only. Even a fallback connector is
            # single-use, and aiohttp closes only resolvers it constructed itself.
            if self._owns_connector:
                self.http.connector = discord.utils.MISSING
                self._owns_connector = False
            try:
                if self._dns is not None:
                    await self._dns.close()
            except Exception:
                response_watch.background_log(log.warning, "HTTP DNS resolver close failed")
            finally:
                self._dns = None

    def dispatch(self, event_name: str, /, *args, **kwargs) -> None:
        if event_name == "interaction" and args:
            it = args[0]
            if getattr(it, "type", None) in (discord.InteractionType.component, discord.InteractionType.modal_submit):
                gateway = kwargs.pop("_gateway", False)
                try:
                    response_watch.watch_response(it)
                    accepted = recovery.admit(it, gateway=gateway)
                except Exception as exc:
                    if tasks.critical(it, exc):
                        raise
                    if busy(exc):
                        tasks.schedule(replies.database_busy(it))
                        return
                    log.exception("Control admission failed for interaction %s", it.id)
                    recovery.refuse(it, "control_failed")
                    return
                if not accepted:
                    recovery.refuse(it, "control_expired")
                    return
                try:
                    recovery.dispatch_control(self, it, gateway=gateway)
                except Exception as exc:
                    if tasks.critical(it, exc):
                        raise
                    # The store or recovery may already have scheduled a callback.
                    log.exception("Control dispatch failed for interaction %s", it.id)
                    return
            else:
                response_watch.watch_response(it)
        super().dispatch(event_name, *args, **kwargs)

    def keep_gateway(self) -> None:
        if self._dns is not None:
            with suppress(Exception):
                gateway = self.ws.gateway
                self._dns.keep_gateway(gateway.raw_host, gateway.port, self.http.connector.family)


@dataclass
class Startup:
    """The universal wall reports the last step and any committed migrations."""
    step: str = "description"
    before: set[int] | None = None
    applied: list[str] | None = None


def prepare_game(*, universal: Startup | None = None):
    progress = universal or Startup()
    progress.step = "resolve_startup"
    GAME.resolve_startup()
    if universal:
        # Separate launches already validate these at import and in main.
        from engine import config
        from engine.text import i18n, preferences

        progress.step = "texts"
        i18n._load_texts(current())
        progress.step = "preferences"
        preferences._available()
        progress.step = "settings"
        config.settings_for(current())
        progress.step = "default variant"
        check_default_variant()
    progress.step = "prepare_decisions"
    recovery.prepare_decisions()
    progress.step = "help"
    if GAME.help:
        help.check(resolve(GAME.help)())
    progress.step = "dead_press"
    return resolve(GAME.commands.dead_press) if GAME.commands.dead_press else None


def before_open(path):
    if GAME.schema.before_open:
        resolve(GAME.schema.before_open)(path, settings.DATA_DIR)


def ledger(filename: str) -> set[int]:
    path = Path(filename)
    if not path.exists():
        return set()
    with closing(connection.connect_read_only(path)) as conn:
        return migrate.applied_versions(conn)


def open_game(client, path, *, universal: Startup | None = None, marker: str | None = None):
    """Separate launches add each group before building the next. Shared clients keep detached groups."""
    progress = universal or Startup()
    progress.step = "before_open"
    with connection._startup_inspection() if universal else nullcontext():
        before_open(path)
    if universal:
        progress.step = "migration ledger"
        progress.before = ledger(path)
    progress.step = "bootstrap and control generation"
    with get_conn(path) as conn:
        # Content loaders can include file names in their progress messages.
        progress.applied = bootstrap(conn, log=None if universal else log.info)
        generation = read_generation(conn)
        if not universal:
            controls.install(generation)
    progress.step = "startup logging"
    log_start(path, progress.applied, separate=not universal)
    progress.step = "command groups"
    groups = (build_group(group, client, path) for group in GAME.commands.groups)
    if not universal:
        return groups
    built = tuple(groups)
    builder = command_sets.Builder(client, built)
    progress.step = "free commands"
    register_free(builder)
    commands = command_sets.GameCommands.collect(GAME.key, builder, built)
    progress.step = "command sizes"
    commands.check_sizes(client.tree)
    progress.step = "control generation"
    controls.install(generation, marker=marker)
    return commands


def log_start(path, applied, *, separate=True):
    if separate:
        log.info("Database ready at %s (%d migration(s) applied)", path, len(applied))
    else:
        log.info("Database ready (%d migration(s) applied)", len(applied))
    if GAME.reports:
        _, message = report.issue_link(settings.ISSUES_URL)
        log.info(message)


def build_group(group, bot, path):
    return resolve(group)(bot, path)


async def after_ready(bot):
    for action in GAME.commands.after_ready:
        await between_items()
        await resolve(action)(bot)


class GameBot(DiscordBot):
    # The restart guide links directly to this entry point by class and method.
    dispatch = DiscordBot.dispatch

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.dead_press = prepare_game()
        self.sheet_changes = set()
        super().__init__(separate=True, db_path=db_path)

    async def setup_hook(self) -> None:
        # login() has set self.user. The gateway is still closed, and sync would affect the logged-in app.
        expected = kit_bot_id() if GAME.first_install else settings.APPLICATION_ID
        if expected is not None:
            if self.user is None or str(self.user.id) != expected:
                if not GAME.first_install:
                    await self.close()
                    raise SystemExit(f"Logged-in account differs from the configured application for {GAME.title}. Stopping before setup.")
                if self.user and expected.isascii() and expected.isdecimal() and len(expected) <= 20:
                    log.error("Logged-in account differs from the test application. Stopping before setup.")
                else:
                    log.error(render("kit_id"))
                await self.close()
                return
            if GAME.first_install:
                log.info(render("kit_start", path=self.db_path))

        # Schema is always brought up to date before any command can run.
        for cog in open_game(self, self.db_path):
            await self.add_cog(cog)
        register_commands(self)

        # Commands are registered globally, so they show in every server the bot is invited to. A server named in
        # DISCORD_GUILD_ID used to hold its own copies (the only ones there were): they are cleared, or that server
        # would list every command twice. A failure to clear is logged and does not stop the start.
        uploaded = False
        try:
            await self.tree.sync()
            uploaded = True
            log.info("Synced commands globally")
        except Exception as e:     # noqa: BLE001 - a refusal, a timeout, a dropped connection: none may stop the start
            # Discord refused the upload (2026-12-19: a description one character too long kept the bot down). It keeps
            # the last set it accepted, so the bot starts and answers the commands Discord still lists; fix and restart.
            log.error("Discord REFUSED the command upload; the bot runs on with the commands of the last upload: %s", e)
        if GAME.first_install and uploaded and settings.DISCORD_GUILD_ID:
            guild = discord.Object(id=int(settings.DISCORD_GUILD_ID))
            try:
                self.tree.clear_commands(guild=guild)
                await self.tree.sync(guild=guild)
                log.info("Cleared the old per-server copies in guild %s", settings.DISCORD_GUILD_ID)
            except Exception as e:     # noqa: BLE001 - a refusal, a timeout, a dropped connection: none may stop the start
                log.warning("Could not clear the per-server copies in guild %s: %s", settings.DISCORD_GUILD_ID, e)

        response_watch.watch_loop(self.is_closed)

    async def on_ready(self) -> None:
        self.keep_gateway()
        await after_ready(self)
        log.info("Logged in and ready.")


def register_free(bot) -> None:
    if GAME.free_roll:
        from engine.discord import roll_command
        roll_command.register_roll(bot)
    for register in GAME.commands.free:
        resolve(register)(bot)
    language.register(bot)
    help.register(bot)
    report.register(bot)


def register_commands(bot: GameBot) -> None:
    register_free(bot)

    @bot.tree.error
    async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        await replies.reply_error(interaction, getattr(error, "original", error), bot.db_path)


def check_default_variant() -> None:
    value = setting(GAME.variant_env).strip().lower() or GAME.default_variant
    if GAME.variant_aliases.get(value, value) not in GAME.variants:
        choices = " or ".join(f"{key} ({render(code)})" for key, code in GAME.variants.items())
        raise SystemExit(f"{GAME.variant_env} has an unknown value. Set it to {choices}, "
                         f"or leave it unset for {GAME.default_variant}.")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    check_default_variant()
    if not settings.DISCORD_TOKEN:
        raise SystemExit(f"DISCORD_TOKEN is missing. Copy {GAME.env_file}.example to {GAME.env_file} and set it.")
    decoded = launch.token_bot_id(settings.DISCORD_TOKEN)
    expected = setting(GAME.env_prefix + "APPLICATION_ID") if GAME.first_install else settings.APPLICATION_ID
    if GAME.first_install and decoded and expected and decoded != expected:
        log.warning("The configured application differs from the login. Using the login identity.")
        expected = decoded
    application = expected or decoded
    if not launch.valid_id(application or "") or (decoded and decoded != application):
        print("Check the application ID before starting.", file=sys.stderr)
        raise SystemExit(instance.CONFIGURATION)
    try:
        with instance.hold(application, instance.module(), settings.ROOT), \
                instance.databases([settings.DB_PATH], instance.module(), settings.ROOT):
            instance.prepare_test()
            if setting("BOT_AUTOCOMPLETE_TYPES") == "1":
                log.warning("Autocomplete types are only available on the universal test application.")
            GameBot().run(settings.DISCORD_TOKEN, log_handler=None)
    except instance.LockFailure as error:
        print(error, file=sys.stderr)
        raise SystemExit(error.code) from None
