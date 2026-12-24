"""Call of Cthulhu's free commands, the sections of its /help, and restart work."""
from __future__ import annotations

from engine.storage.one_tx import one_tx
from apps.discord_bot.play.rolls import check_command, push_delivery
from engine.discord import announcer
# Load the whole restart path during setup so a broken import fails before the first press.
from apps.discord_bot.recovery import question_recovery, screen_recovery  # noqa: F401
from apps.discord_bot.recovery.roll_controls import project
from engine.discord import rolls
from cocbot.campaigns.questions import expire
from engine.storage.connection import get_conn
from engine.discord.help import Guide, Section


def register_check(bot) -> None:
    check = check_command.register_check(bot)
    check_command.register_check_autocompletes(bot, check)


def register_rolls(bot) -> None:
    rolls.register_history(bot, "Your recent checks (private)", "Show one roll in detail (its number, e.g. 12)",
                           project=project, after=push_delivery.resume)


async def expire_questions(bot) -> None:
    with get_conn(bot.db_path) as conn, one_tx(conn):
        expire(conn)


async def sweep(bot) -> None:
    await push_delivery.sweep(bot)
    await announcer.sweep(bot.db_path, bot=bot)


# What each part of /help covers, in table order. The Keeper's tools are for Keepers and assistants alone.
HELP = ("hero", "rolls", "sanity", "fights", "pulp", "campaigns")


def help_page() -> Guide:
    """The sections of /help (engine/discord/help.py): what the commands do, in this game's words."""
    return Guide("help_command", "help_title", 0x2E5E4E, (
        *(Section(f"help_{key}", f"help_{key}_text") for key in HELP),
        Section("help_keeper", "help_keeper_text", audience="gm"),
        Section("help_more", "help_more_text")))
