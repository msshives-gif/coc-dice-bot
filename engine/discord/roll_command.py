"""Roll a dice expression for /roll."""
from __future__ import annotations

import discord
from discord import app_commands

from engine.discord import replies
from engine.config import GAME
from engine.game import resolve
from engine.storage.channel_links import in_thread
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import default_lang, render
from engine.rolling import expression


async def roll_terms(db_path: str, interaction, expr: str, hidden: bool) -> str | None:
    """None when the game has asked which character a named term should use."""
    channel_id = getattr(interaction, "channel_id", None)
    lang = replies.language(db_path, interaction)
    if len(expr.strip()) > expression.MAX_TEXT:
        return f"❌ {render('rd_too_long', lang, limit=expression.MAX_TEXT)}"
    try:
        named = expression.named_terms()
        terms = expression.parse(expr, named)
        if expression.needs_character(terms):
            chooser = GAME.free_roll.choose_character
            if chooser and await resolve(chooser)(db_path, interaction, "roll", dict(expr=expr, hidden=hidden)):
                return None
            with get_conn(db_path) as conn:
                roller = resolve(GAME.free_roll.roller)
                character = roller(conn, interaction.user.id, interaction.guild_id, channel_id)
                named = expression.named_terms(character)
        rolled, total = expression.roll(terms, named, lang)
    except expression.ExpressionError as e:
        return f"❌ {render(e.msg.code, lang, **e.msg.params)}"
    # Padding alone can exceed Discord's message limit even when the roll fits.
    return expression.line(expr.strip() if len(expr) > expression.MAX_TEXT else expr, rolled, total, lang)


def register_roll(bot) -> None:
    spec = GAME.free_roll

    async def send(interaction, expr, hidden):
        if hidden:  # Check before parsing or throwing any dice.
            channel_id = getattr(interaction, "channel_id", None)
            try:
                with get_conn(bot.db_path) as conn:
                    check = resolve(spec.refuse_hidden)
                    check(conn, interaction.user.id, interaction.guild_id, channel_id)
            except CharacterError as e:
                await replies.reply_error(interaction, e, bot.db_path)
                return
        try:
            text = await roll_terms(bot.db_path, interaction, expr, hidden)
            if text is None:
                return
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, bot.db_path)
        if hidden or text.startswith("❌ "):
            await replies.private(interaction, text)
            return
        try:
            await interaction.response.send_message(text)
        except (discord.HTTPException, PermissionError) as exc:
            if isinstance(exc, discord.HTTPException) and exc.code in (10062, 40060):
                raise  # The interaction expired or was already answered.
            if in_thread():
                await replies.private(interaction, replies.error_text(exc, default_lang(), bot.db_path))
                return
            # Only a definite rejection can be retried. Never repeat the throw or send its result again.
            rejected = isinstance(exc, PermissionError) or 400 <= exc.status < 500
            if not rejected or interaction.response.is_done():
                raise
            await replies.private(interaction, render("free_roll_refused", default_lang()))

    if spec.hidden:
        @bot.tree.command(name="roll", description=spec.description)
        @app_commands.describe(expr=spec.expr, hidden=spec.hidden)
        async def roll(interaction: discord.Interaction, expr: str, hidden: bool = False) -> None:
            await send(interaction, expr, hidden)
    else:
        @bot.tree.command(name="roll", description=spec.description)
        @app_commands.describe(expr=spec.expr)
        async def public_roll(interaction: discord.Interaction, expr: str) -> None:
            await send(interaction, expr, False)
