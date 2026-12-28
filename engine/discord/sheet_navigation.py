"""Sheet screen addresses and tab controls preserve the destination across presses and restarts."""
from __future__ import annotations

from functools import partial

import discord

from engine.storage import builds
from engine.discord import screen_tags

EDITOR_ORIGIN = "ed15"


def _tag(view, it, key, character, index, place=None, campaign=None, *, opened=None):
    """A section screen carries its place's code instead of an index, its window and the selected row; a GM's page
    the campaign it was opened for, when it fits."""
    if not 0 <= index < 10**8:
        raise ValueError("Sheet position exceeds the screen hint")
    detail = f"{builds.owner(it.user.id)}.{index}"
    if campaign is not None and screen_tags.fits("j" + key, it.channel_id, character, f"{detail}.{campaign}"):
        detail = f"{detail}.{campaign}"
    if place:
        if not (0 <= place.window < 2**63 and 0 <= place.row < 2**63):
            raise ValueError("Section position exceeds the screen hint")
        # The longest IDs give up the selection first, then the window. The section always fits.
        suffix = f".{campaign}" if campaign is not None else ""
        if opened is not None:
            suffix += f".r{opened}"
        hints = (f"{builds.owner(it.user.id)}.{place.code}.{window}.{row}{suffix}" for window, row in
                 ((place.window, place.row), (place.window, 0), (0, 0)))
        # Never lose a read-only scope. A hint too long even without the row expires privately.
        detail = next((text for text in hints if screen_tags.fits("j" + key, it.channel_id, character, text)), "")
    return screen_tags.tag(view, "j" + key, character, detail, ctx=it,
                           marker=(EDITOR_ORIGIN if place.editor else place.origin) if place else "")


def _row_line(row, marker=""):
    return f"{marker}#{row.id} {row.label}" + (f" · {row.line}" if row.line else "")


def _tabs(view, it, page, index, character, campaign=None):
    """One button a page, its own ID naming the page it opens (and a GM's campaign); the page shown is greyed. The
    view pressed stops once its page is replaced (sheet_open.turn)."""
    from engine.discord import sheet_open  # a tab is turned on top of this module
    for number, tab in enumerate(page.tabs):
        here = number == index
        view.add(tab.label, partial(sheet_open.turn, character=character, index=number, campaign=campaign,
                                    pressed=view), disabled=here, emoji=tab.emoji,
                 style=discord.ButtonStyle.primary if here else discord.ButtonStyle.secondary)
        detail = f"{builds.owner(it.user.id)}.{number}"
        if campaign is not None and screen_tags.fits("jtab", it.channel_id, character, f"{detail}.{campaign}"):
            detail = f"{detail}.{campaign}"     # without it (an ID too long), a restart cannot name the campaign
        screen_tags.tag_item(view.children[-1], "jtab", character, detail, ctx=it)
