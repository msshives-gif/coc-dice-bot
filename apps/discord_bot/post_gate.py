"""Fix run FX13X, X-1: one entry point for a post's buttons that act from a stored roll (cocbot.campaigns.standing):
every item's callback is wrapped so a press after the campaign ended, or after the investigator left it, is answered
privately in words and acts on nothing."""
from __future__ import annotations

import logging
from typing import Callable, Optional, Tuple

import discord

from cocbot.db.connection import get_conn
from cocbot.i18n import localize

log = logging.getLogger(__name__)


def refused(db_path: str, interaction, about: Callable[[], Tuple[Optional[int], Optional[int]]]) -> Optional[str]:
    """The refusal's text in the presser's language, or None when the buttons may act."""
    from cocbot.campaigns.standing import refusal
    from cocbot.preferences import get_language
    campaign_id, investigator_id = about()
    with get_conn(db_path) as conn:
        why = refusal(conn, campaign_id, investigator_id)
        if why is None:
            return None
        lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
    return f"⚠️ {localize(why, lang)}"


async def say(interaction, text: str) -> None:
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text[:2000], ephemeral=True)
        else:
            await interaction.response.send_message(text[:2000], ephemeral=True)
    except discord.HTTPException:       # pragma: no cover - the interaction is gone
        log.warning("Could not answer a press on a closed post")


def gate(view: discord.ui.View, db_path: str, about: Callable[[], Tuple[Optional[int], Optional[int]]]) -> None:
    """Wrap the callback of every item now on the view (call it once its items are added). about(): the post's
    (campaign id, investigator id), read at the press."""
    for item in view.children:
        cb = getattr(item, "callback", None)
        if cb is None or getattr(cb, "fx13x_gated", False):
            continue

        async def run(interaction, _cb=cb):
            text = refused(db_path, interaction, about)
            if text is not None:
                await say(interaction, text)
                return None
            return await _cb(interaction)
        run.fx13x_gated = True          # type: ignore[attr-defined]
        item.callback = run             # type: ignore[assignment]


__all__ = ["gate", "refused", "say"]
