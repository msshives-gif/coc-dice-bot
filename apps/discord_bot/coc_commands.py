"""Call of Cthulhu's free commands and restart work."""
from __future__ import annotations

from io import BytesIO
from typing import Optional

import discord
from discord import app_commands

from engine.storage.one_tx import one_tx
from apps.discord_bot.play.rolls import check_command, roll_history
from engine.discord import announcer, replies
# Load the whole restart path during setup so a broken import fails before the first press.
from apps.discord_bot.recovery import question_recovery, screen_recovery  # noqa: F401
from apps.discord_bot.recovery.dead_buttons import recover_roll_controls
from cocbot.bug_reports import TEXT_LIMIT, report
from cocbot.campaigns.questions import expire
from engine.storage.connection import get_conn
from engine.text.i18n import LANG_NAMES, render
from engine.text.preferences import set_language


def register_report(bot) -> None:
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


def register_check(bot) -> None:
    check = check_command.register_check(bot)
    check_command.register_check_autocompletes(bot, check)


def register_rolls(bot) -> None:
    roll_history.register_rolls(bot, recover_roll_controls)


def register_language(bot) -> None:
    tree = bot.tree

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
                lang = replies.language(conn, interaction)
                text = render("lang_current", lang, name=LANG_NAMES[lang])
            else:
                lang = set_language(conn, interaction.user.id, language.value)
                text = render("lang_set", lang, name=LANG_NAMES[lang])
        await replies.private(interaction, text)


async def expire_questions(bot) -> None:
    with get_conn(bot.db_path) as conn, one_tx(conn):
        expire(conn)


async def sweep(bot) -> None:
    await announcer.sweep(bot.db_path, bot=bot)
