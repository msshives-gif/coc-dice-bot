""""Pick from list" on the weapons page, on the shared picker (engine/discord/picker.py; cocbot/ui/weapon_card.py).

The weapons page opens the picker on the weapons list (by kind, Search, pages, a card of what will be filled in);
Add to sheet puts the weapon on the sheet with every field filled, and the weapons page comes back with it selected
(Edit changes any field). Type it opens the weapons page's Add weapon form, for a weapon the list lacks; "Back to the weapons page" goes back.
"""
from __future__ import annotations

from engine.discord import picker
from engine.text.i18n import render

from apps.discord_bot.posts.panels import Ctx
from cocbot import weapon_list as WL
from cocbot.campaigns.modern import modern_on
from cocbot.characters import sheet_edit
from cocbot.db import repo_investigators
from cocbot.ui.weapon_card import SHEET_LIST, add_blocked

HOST = "weapons"  # stored in the picker's IDs (as a code): keep it


def _ctx(interaction, lang=None) -> Ctx:
    from engine.discord import replies
    return Ctx(interaction.client.db_path, interaction.user.id, getattr(interaction, "guild_id", None),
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


async def _taken(interaction, character, weapon):
    from apps.discord_bot.sheet.sheet_pages import render_weapons
    ctx = _ctx(interaction)
    embed, view = render_weapons(ctx, character, weapon.id)
    text = render("sw_d_list_added", ctx.lang, name=weapon.name)
    if weapon.skill_key == "throw" and (weapon.ammo_capacity or 0) > 1:
        text += "\n" + render("fx18p_carried", ctx.lang)
    await interaction.response.edit_message(content=text, embed=embed, view=view)


async def _back(interaction, character):
    from apps.discord_bot.sheet.sheet_pages import render_weapons
    embed, view = render_weapons(_ctx(interaction), character)
    await interaction.response.edit_message(content=None, embed=embed, view=view)


async def _type_it(interaction, character):
    """The weapons page's Add weapon, from the list: a weapon the list lacks, typed by hand."""
    from apps.discord_bot.posts.panels import service
    from apps.discord_bot.sheet.sheet_pages import WeaponModal

    ctx = _ctx(interaction)
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, character)
    await interaction.response.send_modal(WeaponModal(ctx, inv, from_list=True))


picker.host(picker.Host(HOST, SHEET_LIST, _revision, _take, _taken, _back, _type_it, "sw_d_btn_back_page",
                        full=add_blocked))


async def open_list(interaction, character: int) -> None:
    """The weapons page's "Pick from list"."""
    await picker.open_host(interaction, character, HOST)


def legacy(interaction, character: int):
    """Plan 2.2, exception 1: a `screen:catalogue:` control (any button, menu or the search form of the weapons list
    drawn before the shared picker) opens the picker at the start of the list. Its ID named no kind, search or weapon.
    Removed by the clean-up rule of docs/code/restart.md."""
    return picker.drawn(interaction, character, HOST)


__all__ = ["HOST", "legacy", "open_list"]
