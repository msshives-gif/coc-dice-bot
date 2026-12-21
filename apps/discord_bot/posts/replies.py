"""Language, errors and private replies for roll controls."""
from __future__ import annotations

import logging

import discord

from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import localize
from cocbot.preferences import get_language

log = logging.getLogger(__name__)


def _lang(db_path: str, user_id: int, locale=None) -> str:
    with get_conn(db_path) as conn:
        return get_language(conn, user_id, locale)


def _err(err: Exception, lang: str) -> str:
    if isinstance(err, CharacterError):
        payload = err.args[0] if err.args else str(err)
        return f"⚠️ {localize(payload, lang)}"
    log.exception("Unhandled error in roll UI", exc_info=err)
    return "⚠️ Something went wrong. Please try again."


async def _reply(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)
