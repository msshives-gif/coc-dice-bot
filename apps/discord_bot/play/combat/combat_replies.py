"""Language, private replies and errors for combat controls."""
from __future__ import annotations

from cocbot.db.connection import get_conn
from cocbot.i18n import localize
from cocbot.preferences import get_language


def _lang(db_path: str, interaction) -> str:
    with get_conn(db_path) as conn:
        return get_language(conn, interaction.user.id, getattr(interaction, "locale", None))


async def _say(interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text[:2000], ephemeral=True)
    else:
        await interaction.response.send_message(text[:2000], ephemeral=True)


def _err(e: Exception, lang: str) -> str:
    payload = e.args[0] if e.args else str(e)
    return f"⚠️ {localize(payload, lang)}"
