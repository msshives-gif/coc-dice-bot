"""Roll a dice expression for /roll."""
from __future__ import annotations

import discord
from discord import app_commands

from apps.discord_bot.posts.panels import reply_error, Ctx
from cocbot.campaigns.checks import refuse_hidden_roll, roller_investigator
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import render
from cocbot.preferences import get_language
from cocbot.rolls import expression


def roll_terms(db_path: str, interaction, expr: str) -> str:
    """/roll's line (each term's dice, then the total), or its refusal starting with "❌ ". `db` is the
    damage bonus of the investigator /check would use here."""
    channel_id = getattr(interaction, "channel_id", None)
    with get_conn(db_path) as conn:
        lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
        try:
            terms = expression.parse(expr)
        except expression.ExpressionError as e:
            return f"❌ {render(e.msg.code, lang, **e.msg.params)}"
        bonus = None
        if expression.needs_damage_bonus(terms):
            inv = roller_investigator(conn, interaction.user.id, interaction.guild_id, channel_id)
            if inv is None:
                return f"❌ {render('rd_no_investigator', lang)}"
            bonus = expression.damage_bonus_of(inv)
            if bonus is None:
                return f"❌ {render('rd_no_str_siz', lang, name=inv.name)}"
    rolled, total = expression.roll(terms, bonus, lang)
    return expression.line(expr, rolled, total, lang)


def register_roll(bot) -> None:
    tree = bot.tree

    @tree.command(name="roll", description="Roll dice like d20, 2d6+1, 1d3+1d4, 1d8+db.")
    @app_commands.describe(expr="Dice expression (e.g., d20, 2d6+1, 1d10+1d6, 1d8+db for your damage bonus)",
                           hidden="Only you see the result (a campaign's players cannot use it in the campaign's channels)")
    async def roll(interaction: discord.Interaction, expr: str, hidden: bool = False) -> None:
        if hidden:      # refused as /check hidden:true is (before the expression is read; nothing rolled)
            lang, channel_id = "en", getattr(interaction, "channel_id", None)
            try:
                with get_conn(bot.db_path) as conn:
                    lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
                    refuse_hidden_roll(conn, interaction.user.id, interaction.guild_id, channel_id)
            except CharacterError as e:
                await reply_error(interaction, e, Ctx(bot.db_path, interaction.user.id, interaction.guild_id, lang,
                                                      channel_id))
                return
        text = roll_terms(bot.db_path, interaction, expr)      # every expression, term by term
        if text.startswith("❌ "):
            await interaction.response.send_message(text, ephemeral=True)
            return
        await interaction.response.send_message(text, **({"ephemeral": True} if hidden else {}))
