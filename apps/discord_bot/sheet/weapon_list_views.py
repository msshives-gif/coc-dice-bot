""""Pick from list" on the weapons page, on the shared picker (engine/discord/picker.py; cocbot/ui/weapon_card.py).

The weapons page opens the picker on the weapons list (by kind, Search, pages, a card of what will be filled in);
Add to sheet puts the weapon on the sheet with every field filled, and the weapons page comes back with it selected
(Edit changes any field). Type it opens the weapons page's Add weapon form, for a weapon the list lacks; "Back to the weapons page" goes back.
"""
from __future__ import annotations

import time
from collections import OrderedDict
from typing import Optional, Tuple

from engine.storage import builds
from engine.discord import picker, pick_sources, replies, sections, sheets, sheet_navigation, sheet_viewer
from engine.text.i18n import render

from apps.discord_bot.posts.panels import PANEL_TIMEOUT, Ctx
from apps.discord_bot.sheet.sheet_view import PAGES
from cocbot import weapon_list as WL
from cocbot.campaigns.modern import modern_on
from cocbot.characters import sheet_edit
from cocbot.db import repo_investigators
from cocbot.ui.weapon_card import SHEET_LIST, add_blocked

HOST = "weapons"  # stored in the picker's IDs (as a code): keep it


PLACE = sheet_viewer.Place("story", HOST)


def context(interaction, lang=None) -> Ctx:
    return Ctx(interaction.client.db_path, builds.owner(interaction.user.id), getattr(interaction, "guild_id", None),
               lang or replies.language(interaction.client.db_path, interaction), getattr(interaction, "channel_id", None))


def _revision(tx, character):
    """The weapons page's own revision (coc_sheets.rev): any sheet write since the card makes it stale."""
    return repo_investigators.get(tx, character).rev


def _take(tx, viewer, entry, kind, revision):
    """Add to sheet, under the picker's write: the weapon read again for this sheet's game and ruleset, against the
    revision the card was drawn at."""
    inv = repo_investigators.get(tx, viewer.character)
    found = WL.get(entry)
    WL.require(found, modern_on(tx, inv), inv.ruleset)
    return sheet_edit.SheetRestService(tx).add_weapon(viewer.user, inv.id, expect_rev=revision,
                                                      **WL.sheet_fields(found, inv.ruleset, viewer.lang))


async def _taken(interaction, character, weapon, *, place=PLACE):
    ctx = context(interaction)
    _, view = sheets._draw(interaction, character, "rows", place=place._replace(row=weapon.id))
    text = render("sw_d_list_added", ctx.lang, name=weapon.name)
    if weapon.skill_key == "throw" and (weapon.ammo_capacity or 0) > 1:
        text += "\n" + render("fx18p_carried", ctx.lang)
    await replies.screen(interaction, text, view)


async def _back(interaction, character, *, place=PLACE):
    await sheets.show(interaction, character, key="rows", place=place)


async def _type_it(interaction, character, *, place=PLACE):
    await sheets.edit(interaction, character, HOST, place=place)


async def _reload(interaction, *, character, place, revision, row):
    from apps.discord_bot.play.combat.ammo_views import ReloadView, SheetReload
    ctx = context(interaction)
    view = ReloadView(ctx.db_path, ctx.owner_id, character, row.id, row.label, ctx.lang,
                      sheet=SheetReload(place, revision, interaction.channel_id))
    sheet_navigation._tag(view, interaction, "sec", character, 0, place)
    await view.ask(interaction)


sections.link("reload", _reload)
picker.host(pick_sources.Host(HOST, SHEET_LIST, _revision, _take, _taken, _back, _type_it, "sw_d_btn_back_page",
                        full=add_blocked))


EDITOR = PLACE._replace(editor=PAGES.index("story"))
REVIEW = PLACE._replace(origin="ce15")


# The picker recognizes module functions across reloads. No closure may replace an existing host.
async def _editor_taken(interaction, character, weapon):
    await _taken(interaction, character, weapon, place=EDITOR)


async def _editor_back(interaction, character):
    await _back(interaction, character, place=EDITOR)


async def _editor_type(interaction, character):
    await _type_it(interaction, character, place=EDITOR)


picker.host(pick_sources.Host(HOST + "_editor", SHEET_LIST, _revision, _take, _editor_taken,
                        _editor_back, _editor_type, "sw_d_btn_back_page", full=add_blocked))


async def _review_taken(interaction, character, weapon):
    await _taken(interaction, character, weapon, place=REVIEW)


async def _review_back(interaction, character):
    await _back(interaction, character, place=REVIEW)


async def _review_type(interaction, character):
    await _type_it(interaction, character, place=REVIEW)


# The Review pages a weapons page opened from a live Review goes back to, bound to that message (the list is drawn
# on the Review's own message) for as long as a private screen lives, at most LIMIT of them. Each copy has its own
# message, so copies never share one. An unknown, expired or old (`ce15`) control opens Review's first pages.
_FROM_REVIEW: "OrderedDict[int, Tuple[float, int, dict]]" = OrderedDict()
LIMIT = 512


def _message(interaction) -> Optional[int]:
    return getattr(getattr(interaction, "message", None), "id", None)


def from_review(interaction, character, pages) -> None:
    """Remember, on the message being turned into the weapons page, the Review pages it was opened from."""
    message, now = _message(interaction), time.monotonic()
    for key in [k for k, (until, _, _) in _FROM_REVIEW.items() if until <= now]:
        del _FROM_REVIEW[key]
    if message is None:
        return
    _FROM_REVIEW.pop(message, None)
    _FROM_REVIEW[message] = (now + PANEL_TIMEOUT, character, dict(pages))
    while len(_FROM_REVIEW) > LIMIT:
        _FROM_REVIEW.popitem(last=False)


def _pages_back(interaction, character) -> dict:
    until, whose, pages = _FROM_REVIEW.pop(_message(interaction), (0.0, None, {}))
    return pages if whose == character and until > time.monotonic() else {}


async def _review(interaction, *, character, **kwargs):
    from apps.discord_bot.creation.creation_views import render_step
    from engine.errors import CharacterError
    pages = _pages_back(interaction, character)
    try:
        embed, view = render_step(context(interaction), character, "review", **pages)
    except CharacterError:
        return await sheets.show(interaction, character, key="edit")
    await replies.edit_private(interaction, getattr(view, "lead", ""), view, embed=embed, fallback=True)


sections.link(REVIEW.origin, _review)
picker.host(pick_sources.Host(HOST + "_review", SHEET_LIST, _revision, _take, _review_taken,
                        _review_back, _review_type, "sw_d_btn_back_page", full=add_blocked))


def legacy(interaction, character: int):
    """Plan 2.2, exception 1: a `screen:catalogue:` control (any button, menu or the search form of the weapons list
    drawn before the shared picker) opens the picker at the start of the list. Its ID named no kind, search or weapon.
    Removed by the clean-up rule of docs/code/restart.md."""
    return picker.drawn(interaction, character, HOST)


__all__ = ["HOST", "PLACE", "context", "from_review", "legacy"]
