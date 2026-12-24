"""One entry point for a post's buttons that act from a stored roll (cocbot.campaigns.standing):
every item's callback is wrapped so a press after the campaign ended, or after the investigator left it, is answered
privately in words and acts on nothing."""
from __future__ import annotations

from typing import Callable, Optional, Tuple

import discord

from engine.discord import replies
from engine.storage.connection import get_conn
from engine.text.i18n import localize
from cocbot.campaigns.standing import refusal


def refused(db_path: str, interaction, about: Callable[[], Tuple[Optional[int], Optional[int]]]) -> Optional[str]:
    """The refusal's text in the presser's language, or None when the buttons may act."""
    campaign_id, investigator_id = about()
    with get_conn(db_path) as conn:
        why = refusal(conn, campaign_id, investigator_id)
        if why is None:
            return None
        lang = replies.language(conn, interaction)
    return f"⚠️ {localize(why, lang)}"


def gate(view: discord.ui.View, db_path: str, about: Callable[[], Tuple[Optional[int], Optional[int]]]) -> None:
    """Wrap the callback of every item now on the view (call it once its items are added). about(): the post's
    (campaign id, investigator id), read at the press."""
    for item in getattr(view, "all_controls", view.children):
        cb = getattr(item, "callback", None)
        if cb is None or getattr(cb, "standing_gated", False):
            continue

        async def run(interaction, _cb=cb):
            text = refused(db_path, interaction, about)
            if text is not None:
                await replies.private(interaction, text)
                return None
            return await _cb(interaction)
        run.standing_gated = True          # type: ignore[attr-defined]
        item.callback = run             # type: ignore[assignment]


__all__ = ["gate", "refused"]
