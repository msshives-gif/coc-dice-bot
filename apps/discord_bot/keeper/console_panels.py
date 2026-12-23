"""Build and refresh private Console panels and page through waiting questions."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Callable, Iterator, Optional, Tuple

import discord

from engine.discord import replies
from apps.discord_bot.posts.panels import Ctx
from engine.discord.screen_tags import tag
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text import limits
from engine.text.i18n import label, render
from cocbot.ui.keeper_text import Screen, WAITING_PAGE, waiting_text
from engine.text.post_text import split_message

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

def with_waiting(screen, view, items, start, rebuild):
    tag(view, "console", getattr(view, "investigator_id", 0), view.campaign_id)
    embed = to_embed(screen)
    if not items:
        return embed, view
    decisions = [item for item in items if not item.player_roll]
    rolls = [item for item in items if item.player_roll]
    longest = max(len(decisions), len(rolls))
    if start >= longest:
        start = 0
    heading = "\n".join(filter(None, (waiting_text(group, view.ctx.lang, start, channel_id=view.ctx.channel_id)
                                      for group in (decisions, rolls))))
    body = heading + "\n\n" + screen.description
    if len(body) > 4096:  # a full roster can already occupy the whole description
        cut = body.rfind("\n", 0, 4096)
        tail = body[cut + 1:]
        body = body[:cut]
        for part in split_message(tail, 1024):
            embed.add_field(name="\u200b", value=part or "—", inline=False)
    embed.description = body
    # Links count at their full length. Shorten the tail (recent history first)
    # if the detail fields together would put the embed over Discord's limit.
    excess = len(embed) - limits.EMBED_TOTAL
    for index, field in reversed(list(enumerate(embed.fields))):
        if excess <= 0:
            break
        limit = max(1, len(field.value) - excess)
        # History (a timestamp a line) keeps whole lines, so a kept line never ends inside its markup.
        value = limits.fit(field.value, limit, separators=(), lines_only="<t:" in field.value)
        embed.set_field_at(index, name=field.name, value=value, inline=False)
        excess -= len(field.value) - len(value)
    if longest > WAITING_PAGE:
        target = start + WAITING_PAGE if start + WAITING_PAGE < longest else 0
        button = discord.ui.Button(row=2, label=label("wl_page", view.ctx.lang, 80,
                                   first=target + 1, last=min(target + WAITING_PAGE, longest)))

        async def page(interaction):
            await show(interaction, view.ctx, lambda: rebuild(target))

        button.callback = page
        view.add_item(button)
        tag(view, "console", getattr(view, "investigator_id", 0), view.campaign_id)
    return embed, view


async def show(interaction: discord.Interaction, ctx: Ctx, builder: Callable[[], Tuple[discord.Embed, discord.ui.View]],
               content: Optional[str] = None) -> None:
    """Rebuild a screen and replace the panel message with it (errors go to an ephemeral reply)."""
    try:
        embed, view = builder()
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await interaction.response.edit_message(content=content, embed=embed, view=view)
