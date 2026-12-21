from __future__ import annotations

import logging
from io import BytesIO
from typing import Optional

from apps.discord_bot.posts import announcer
import discord
from discord import app_commands
from discord.ext import commands

from apps.discord_bot.campaigns.campaign_cog import CampaignCog
from apps.discord_bot.keeper.keeper_cog import KeeperCog
from apps.discord_bot.sheet.characters_cog import CharacterCog
from apps.discord_bot.play.luck.pulp_cog import PulpCog
from apps.discord_bot.play.rolls.check_command import register_check, register_check_autocompletes
from apps.discord_bot.play.rolls.roll_command import register_roll
from apps.discord_bot.play.rolls.roll_history import register_rolls
from apps.discord_bot.posts.panels import reply_error
# The restart path is imported at start-up, not at the first press: a fault in it shows in the start-up log.
from apps.discord_bot.recovery import dead_buttons, question_recovery, screen_recovery  # noqa: F401
from cocbot.bug_reports import TEXT_LIMIT, issue_link, report
from cocbot.config import kit_bot_id, settings
from cocbot.db.connection import get_conn
from cocbot.db.bootstrap import bootstrap
from cocbot.i18n import render, LANG_NAMES
from cocbot.campaigns.questions import expire
from cocbot.preferences import get_language, set_language
from cocbot.rulesets import ENV_DEFAULT, default_ruleset
from apps.discord_bot.recovery.dead_buttons import catch, damage_again
from apps.discord_bot.keeper.adjust_commands import register_adjust

log = logging.getLogger("cocbot")


class CocBot(commands.Bot):
    def __init__(self, db_path: Optional[str] = None) -> None:
        intents = discord.Intents.default()
        # no message the bot sends notifies anyone (none relies on it; names chosen by users, such as a
        # hero named "@everyone", are shown as text only)
        super().__init__(tree_cls=announcer.Tree, command_prefix=commands.when_mentioned, intents=intents,
                         activity=discord.Game(render("kit_activity")) if kit_bot_id() is not None else None,
                         allowed_mentions=discord.AllowedMentions.none())
        self.db_path = str(db_path or settings.DB_PATH)
        self.b16b_started_at = discord.utils.utcnow()     # posts made before this are a restart's

    def dispatch(self, event_name: str, /, *args, **kwargs) -> None:
        # a press no live view answers is told so (apps/discord_bot/recovery/dead_buttons.py); checked here, in
        # the same synchronous call in which discord.py handed the press to its view store
        if event_name == "interaction" and args:
            catch(self, args[0])
        super().dispatch(event_name, *args, **kwargs)

    async def setup_hook(self) -> None:
        # login() has set self.user. The gateway is still closed, and sync would affect the logged-in app.
        expected = kit_bot_id()          # blank counts as unset: a stray line must not stop the live service
        if expected is not None:
            if self.user is None or str(self.user.id) != expected:
                if self.user and expected.isascii() and expected.isdecimal() and len(expected) <= 20:
                    log.error(render("kit_mismatch", actual=self.user.id, expected=expected))
                else:
                    log.error(render("kit_id"))
                await self.close()
                return
            log.info(render("kit_start", path=self.db_path))

        # Schema is always brought up to date before any command can run.
        with get_conn(self.db_path) as conn:
            applied = bootstrap(conn, log=log.info)
        log.info("Database ready at %s (%d migration(s) applied)", self.db_path, len(applied))
        log.info(issue_link(settings.ISSUES_URL)[1])

        await self.add_cog(CharacterCog(self, self.db_path))
        await self.add_cog(CampaignCog(self, self.db_path))
        await self.add_cog(KeeperCog(self, self.db_path))
        await self.add_cog(PulpCog(self, self.db_path))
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
        if uploaded and settings.DISCORD_GUILD_ID:     # never clear a server's own copies when the global set is not up
            guild = discord.Object(id=int(settings.DISCORD_GUILD_ID))
            try:
                self.tree.clear_commands(guild=guild)
                await self.tree.sync(guild=guild)
                log.info("Cleared the old per-server copies in guild %s", settings.DISCORD_GUILD_ID)
            except Exception as e:     # noqa: BLE001 - a refusal, a timeout, a dropped connection: none may stop the start
                log.warning("Could not clear the per-server copies in guild %s: %s", settings.DISCORD_GUILD_ID, e)

    async def on_ready(self) -> None:
        with get_conn(self.db_path) as conn, conn:
            expire(conn)
        await announcer.sweep(self.db_path, bot=self)
        log.info("Logged in as %s (id=%s)", self.user, self.user.id if self.user else "?")


def register_commands(bot: CocBot) -> None:
    tree = bot.tree

    # No sheet edits. Even checking for pending announcements could block again after a busy refusal.
    @tree.command(name="report", description=render("rep_command"), announce=False)
    @app_commands.describe(text=render("rep_text", limit=TEXT_LIMIT), roll=render("rep_roll"))
    async def report_bug(interaction: discord.Interaction, text: app_commands.Range[str, 1, TEXT_LIMIT],
                         roll: Optional[int] = None) -> None:
        with get_conn(bot.db_path) as conn:
            reply = report(conn, interaction.user.id, interaction.guild_id, interaction.channel_id,
                           getattr(interaction, "locale", None), text, roll)
        if reply.body:
            try:
                file = discord.File(BytesIO(reply.body.encode("utf-8")), filename=reply.filename)
                await interaction.response.send_message(reply.text, file=file, ephemeral=True, suppress_embeds=True)
                return
            except Exception:
                # Do not save twice or ask for an attachment that never arrived.
                if interaction.response.is_done():
                    await interaction.followup.send(reply.fallback, ephemeral=True, suppress_embeds=True)
                    return
        await interaction.response.send_message(reply.fallback or reply.text, ephemeral=True, suppress_embeds=True)

    register_roll(bot)
    check = register_check(bot)
    register_rolls(bot, damage_again)
    register_check_autocompletes(bot, check)

    @tree.command(name="language", description="Display language for creation steps and skill lists")
    @app_commands.describe(language="English, Chinese, or both")
    @app_commands.choices(language=[
        app_commands.Choice(name="English", value="en"),
        app_commands.Choice(name="Chinese (Simplified)", value="zh"),
        app_commands.Choice(name="Bilingual (English + Chinese)", value="both"),
    ])
    async def language(interaction: discord.Interaction,
                       language: Optional[app_commands.Choice[str]] = None) -> None:
        with get_conn(bot.db_path) as conn:
            if language is None:
                lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
                text = render("lang_current", lang, name=LANG_NAMES[lang])
            else:
                lang = set_language(conn, interaction.user.id, language.value)
                text = render("lang_set", lang, name=LANG_NAMES[lang])
        await interaction.response.send_message(text, ephemeral=True)

    @tree.error
    async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        # Single error funnel for every command (including the /character group):
        # user-facing CharacterErrors are shown as-is, anything else is logged.
        await reply_error(interaction, getattr(error, "original", error))

    register_adjust(bot)        # /adjust


def check_default_ruleset() -> None:
    """Start-up check: an unknown COC_DEFAULT_RULESET would make every new investigator fail later."""
    try:
        default_ruleset()
    except ValueError:
        raise SystemExit(f"{ENV_DEFAULT} has an unknown value. Set it to coc7e (standard Call of Cthulhu 7e) "
                         f"or pulp (Pulp Cthulhu), or leave it unset for coc7e.") from None


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    check_default_ruleset()
    if not settings.DISCORD_TOKEN:
        raise SystemExit("DISCORD_TOKEN is missing. Copy .env.example to .env and set it.")
    CocBot().run(settings.DISCORD_TOKEN, log_handler=None)


if __name__ == "__main__":
    main()
