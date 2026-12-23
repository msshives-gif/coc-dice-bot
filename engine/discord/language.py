"""`/language`: the display language a person chooses, offered by any game with two or more languages."""
from __future__ import annotations

from typing import Optional

import discord
from discord import app_commands

from engine.discord import replies
from engine.storage.connection import get_conn
from engine.text.i18n import LANG_NAMES, LANGS, both, render
from engine.text.preferences import set_language


def confirmation(lang: str) -> str:
    """The shared sentence, then the game's note in the same language (`lang_note`, empty unless the game has one)."""
    def one(column):
        return render("lang_set", column, name=LANG_NAMES[lang]) + render("lang_note", column)
    return both(one(LANGS[0]), one(LANGS[1])) if lang == "both" else one(lang)


def register(bot) -> None:
    """The choices are the game's languages (and both, for a pair), named as `Texts.languages` names them."""
    if len(LANG_NAMES) < 2:
        return

    @bot.tree.command(name="language", description=render("language_command"))
    @app_commands.describe(language=render("language_option"))
    @app_commands.choices(language=[app_commands.Choice(name=name, value=code) for code, name in LANG_NAMES.items()])
    async def language(interaction: discord.Interaction,
                       language: Optional[app_commands.Choice[str]] = None) -> None:
        with get_conn(bot.db_path) as conn:
            if language is None:
                lang = replies.language(conn, interaction)
                text = render("lang_current", lang, name=LANG_NAMES[lang])
            else:
                text = confirmation(set_language(conn, interaction.user.id, language.value))
        await replies.private(interaction, text)
