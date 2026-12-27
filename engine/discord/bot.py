"""Discord startup and interaction dispatch for the chosen game."""
from __future__ import annotations

import logging
from contextlib import suppress
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from discord.state import ConnectionState

# Settings load the chosen texts before any Discord feature builds labels.
from engine.config import GAME, kit_bot_id, setting, settings
from engine.launch import logger
from engine.bootstrap import bootstrap
from engine.storage.connection import get_conn
from engine.storage.generation import read_generation
from engine.game import resolve
from engine.text.i18n import render
from engine.discord import announcer, controls, help, language, recovery, replies, report, response_watch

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


class GameBot(commands.Bot):
    def _get_state(self, **options):
        return _State(dispatch=self.dispatch, handlers=self._handlers, hooks=self._hooks, http=self.http, **options)

    def __init__(self, db_path: Optional[str] = None) -> None:
        GAME.resolve_startup()
        recovery.prepare_decisions()
        if GAME.help:  # a guide that could not answer as declared stops here, before login and any migration
            help.check(resolve(GAME.help)())
        self.dead_press = resolve(GAME.commands.dead_press) if GAME.commands.dead_press else None
        self.sheet_changes = set()
        intents = discord.Intents.default()
        # no message the bot sends notifies anyone (none relies on it; names chosen by users, such as a
        # hero named "@everyone", are shown as text only)
        super().__init__(tree_cls=announcer.Tree, command_prefix=commands.when_mentioned, intents=intents,
                         http_trace=response_watch.http_trace(),
                         activity=discord.Game(render("kit_activity")) if kit_bot_id() is not None else None,
                         allowed_mentions=discord.AllowedMentions.none())
        self.db_path = str(db_path or settings.DB_PATH)
        self.started_at = discord.utils.utcnow()     # posts made before this are a restart's
        self._dns = None
        self._owns_connector = False

    async def login(self, token: str) -> None:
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
                except Exception:
                    log.exception("Control admission failed for interaction %s", it.id)
                    recovery.refuse(it, "control_failed")
                    return
                if not accepted:
                    recovery.refuse(it, "control_expired")
                    return
                try:
                    recovery.dispatch_control(self, it, gateway=gateway)
                except Exception:
                    # The store or recovery may already have scheduled a callback.
                    log.exception("Control dispatch failed for interaction %s", it.id)
                    return
            else:
                response_watch.watch_response(it)
        super().dispatch(event_name, *args, **kwargs)

    async def setup_hook(self) -> None:
        # login() has set self.user. The gateway is still closed, and sync would affect the logged-in app.
        expected = kit_bot_id() if GAME.first_install else settings.APPLICATION_ID
        if expected is not None:
            if self.user is None or str(self.user.id) != expected:
                if not GAME.first_install:
                    actual = self.user.id if self.user else "unknown"
                    await self.close()
                    raise SystemExit(f"Logged in as {actual}, expected {expected} for {GAME.title}. Stopping before setup.")
                if self.user and expected.isascii() and expected.isdecimal() and len(expected) <= 20:
                    log.error(render("kit_mismatch", actual=self.user.id, expected=expected))
                else:
                    log.error(render("kit_id"))
                await self.close()
                return
            if GAME.first_install:
                log.info(render("kit_start", path=self.db_path))

        # Schema is always brought up to date before any command can run.
        if GAME.schema.before_open:
            resolve(GAME.schema.before_open)(self.db_path, settings.DATA_DIR)
        with get_conn(self.db_path) as conn:
            applied = bootstrap(conn, log=log.info)
            controls.install(read_generation(conn))
        log.info("Database ready at %s (%d migration(s) applied)", self.db_path, len(applied))
        if GAME.reports:
            log.info(report.issue_link(settings.ISSUES_URL)[1])
        for group in GAME.commands.groups:
            await self.add_cog(resolve(group)(self, self.db_path))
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
        if self._dns is not None:
            with suppress(Exception):
                gateway = self.ws.gateway
                self._dns.keep_gateway(gateway.raw_host, gateway.port, self.http.connector.family)
        for action in GAME.commands.after_ready:
            await resolve(action)(self)
        log.info("Logged in as %s (id=%s)", self.user, self.user.id if self.user else "?")


def register_commands(bot: GameBot) -> None:
    for register in GAME.commands.free:
        resolve(register)(bot)
    language.register(bot)
    help.register(bot)
    report.register(bot)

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
    GameBot().run(settings.DISCORD_TOKEN, log_handler=None)
