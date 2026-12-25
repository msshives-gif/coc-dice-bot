"""Build and refresh private Console panels."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Callable, Iterator, Optional, Tuple

import discord

from engine.discord import replies
from apps.discord_bot.posts.panels import Ctx
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text import limits
from engine.text.i18n import render
from cocbot.ui.keeper_text import Screen

ROSTER_COLOR = discord.Color.dark_purple()


@contextmanager
def campaigns(ctx: Ctx) -> Iterator[CampaignService]:
    with get_conn(ctx.db_path) as conn:
        yield CampaignService(conn)


def to_embed(screen: Screen, color: discord.Color = ROSTER_COLOR) -> discord.Embed:
    e = discord.Embed(title=screen.title, description=screen.description or None, color=color)
    for name, value in screen.fields:
        e.add_field(name=limits.fit(name, limits.FIELD_NAME, separators=()),
                    value=limits.fit(value or "—", limits.FIELD_VALUE, separators=()), inline=False)
    if screen.footer:
        e.set_footer(text=screen.footer)
    return e


def panel_text(ctx: Ctx, code: str, **kw) -> str:
    return render(code, ctx.lang, **kw)


# --- screens -----------------------------------------------------------------------------

async def show(interaction: discord.Interaction, ctx: Ctx, builder: Callable[[], Tuple[discord.Embed, discord.ui.View]],
               content: Optional[str] = None) -> None:
    """Rebuild a screen and replace the panel message with it (errors go to an ephemeral reply)."""
    try:
        embed, view = builder()
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await replies.edit_private(interaction, content, view, embed=embed, fallback=True)
