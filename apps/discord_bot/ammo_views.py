"""Batch 15, lane A: ammunition on Discord (cocbot.combat_ammo; docs/ROLLS.md "Ammunition").

An attack with an empty sheet gun is refused before anything is rolled, privately, with one press to reload: Reload
sets the count to the magazine's size (SheetRestService.reload_weapon); when the size is not known yet it is asked once
in a small form and stored. The player then rolls again. A shotgun's two shots (/check shots:2) first ask whether they
go at one target or at two (TargetView), then the shots are made as asked.
"""
from __future__ import annotations

import dataclasses
import logging
from typing import Optional

import discord

from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render

log = logging.getLogger(__name__)

WINDOW = 10 * 60                # the refusal's and the question's buttons stay this long


async def _send(interaction, text: str, view=None) -> None:
    kw = {"ephemeral": True}
    if view is not None:
        kw["view"] = view
    if interaction.response.is_done():
        await interaction.followup.send(text[:2000], **kw)
    else:
        await interaction.response.send_message(text[:2000], **kw)


async def empty_reply(db_path: str, interaction, e: Exception, lang: str, *, player: object = None,
                      campaign_id: Optional[int] = None) -> bool:
    """When ``e`` is an empty gun's refusal: the refusal in words with Reload, privately; True. False otherwise. Fix run
    FX15W, W-6: ``player`` and ``campaign_id``, a Keeper's roll for that player's investigator: the Keeper's Reload
    reloads it (the sheet's writer acting for the player, the Keeper's role read again at the press)."""
    from cocbot.combat_ammo import EmptyGun, ShortGun
    if not isinstance(e, EmptyGun):
        return False
    view = ReloadView(db_path, interaction.user.id, e.investigator_id, e.weapon_id, e.name, lang, player=player,
                      campaign_id=campaign_id, uses=e.uses)
    # batch 16, lane C1: too few rounds for the shots asked says what can be fired, and offers Reload too
    key = "fx17b_empty_uses" if e.uses else "b15a_empty_ask"
    text = localize(e.args[0], lang) if isinstance(e, ShortGun) else render(key, lang, weapon=e.name)
    if e.listed:                                # picked from the list by the name of the sheet's own gun
        text += "\n" + render("b16c1_listed_is_sheet", lang, weapon=e.name)
    await _send(interaction, f"⚠️ {text}", view)
    return True


def _size(db_path: str, weapon_id: int):
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT ammo_capacity FROM investigator_weapons WHERE weapon_id=?", (int(weapon_id),)).fetchone()
    return None if r is None else r[0]


def reload(db_path: str, user_id: object, investigator_id: int, weapon_id: int, size=None):
    """The sheet's writer (SheetRestService.reload_weapon): the weapon as reloaded. Batch 16, lane C1: whom the press
    acts as (the owner, or a Keeper of a campaign the investigator is active in now) is read in the same transaction."""
    from apps.discord_bot.weapon_pick_views import acting_for
    from cocbot.characters.sheet_rest import SheetRestService
    from cocbot.pulp.one_tx import one_tx
    with get_conn(db_path) as conn, one_tx(conn) as tx:
        actor = acting_for(tx, user_id, investigator_id)
        return SheetRestService(tx).reload_weapon(actor, investigator_id, weapon_id, size)


class ReloadView(discord.ui.View):
    """Reload: the count set to the magazine's size, or the size asked first when it is not known."""

    def __init__(self, db_path: str, owner: object, investigator_id: int, weapon_id: int, name: str, lang: str, *,
                 player: object = None, campaign_id: Optional[int] = None, uses: bool = False):
        super().__init__(timeout=WINDOW)
        self.uses = uses
        self.db_path, self.owner, self.investigator_id, self.weapon_id, self.name, self.lang = \
            db_path, str(owner), int(investigator_id), int(weapon_id), name, lang
        self.player, self.campaign_id = player, campaign_id       # fix run FX15W, W-6: a Keeper's Reload
        self.reload_button = discord.ui.Button(label=label("b15a_btn_reload", lang, 80, weapon=name[:50]), emoji="🔄",
                                               style=discord.ButtonStyle.primary)
        self.reload_button.callback = self._press  # type: ignore[assignment]
        self.add_item(self.reload_button)

    async def interaction_check(self, interaction) -> bool:
        if str(interaction.user.id) != self.owner:
            await interaction.response.send_message(render("panel_not_yours", self.lang), ephemeral=True)
            return False
        return True

    async def _press(self, interaction) -> None:
        if _size(self.db_path, self.weapon_id) is None:
            await interaction.response.send_modal(SizeModal(self))
            return
        await self.done(interaction, None)

    async def done(self, interaction, size) -> None:
        try:                                    # batch 16, lane C1: who may reload is read at the press (reload)
            w = reload(self.db_path, interaction.user.id, self.investigator_id, self.weapon_id, size)
        except CharacterError as e:
            await _send(interaction, f"⚠️ {localize(e.args[0] if e.args else e, self.lang)}")
            return
        self.stop()
        text = render("fx17b_refill" if self.uses else "b15a_reloaded", self.lang, weapon=w.name, n=w.ammo)
        if getattr(interaction, "message", None) is not None and not interaction.response.is_done():
            await interaction.response.edit_message(content=text, view=None)
        else:
            await _send(interaction, text)


class SizeModal(discord.ui.Modal):
    """The magazine's size, asked once (stored with the weapon), then the reload."""

    def __init__(self, parent):
        super().__init__(title=label("b15a_size_title", parent.lang, 45, weapon=parent.name[:30]))
        self.parent = parent
        self.size = discord.ui.TextInput(label=label("b15a_size_field", parent.lang, 45), required=True, max_length=3,
                                         placeholder=label("b15a_size_ph", parent.lang, 100))
        self.add_item(self.size)

    async def on_submit(self, interaction) -> None:
        await self.parent.done(interaction, str(self.size.value or "").strip())


# --- a shotgun's two shots: one target or two ------------------------------------------------------------------

async def ask_targets(db_path: str, interaction, args, lang: str) -> None:
    from apps.discord_bot.weapon_pick_views import _latest_roll, pinned
    view = TargetView(db_path, interaction, args, lang, _latest_roll(db_path, interaction.user.id))
    view.pin = pinned(db_path, interaction.user.id, interaction, args.target_or_skill)     # batch 16, lane C1
    await _send(interaction, render("b15a_targets_ask", lang), view)


class TargetView(discord.ui.View):
    """Both shots at one target (no penalty die; both hits to one participant) or at two (the second shot with a
    penalty die; each hit applied on its own). Answered once; nothing is rolled before."""

    def __init__(self, db_path: str, original, args, lang: str, before: int):
        super().__init__(timeout=WINDOW)
        self.db_path, self.original, self.args, self.lang, self.before = db_path, original, args, lang, before
        self.owner = str(original.user.id)
        self.pin: Optional[tuple] = None        # batch 16, lane C1: (campaign, investigator) the shots were asked for
        self.used = False
        self.same_button = discord.ui.Button(label=label("b15a_btn_same", lang, 80), emoji="🎯",
                                             style=discord.ButtonStyle.primary)
        self.same_button.callback = self._same  # type: ignore[assignment]
        self.two_button = discord.ui.Button(label=label("b15a_btn_two", lang, 80), emoji="↔️",
                                            style=discord.ButtonStyle.secondary)
        self.two_button.callback = self._two  # type: ignore[assignment]
        self.add_item(self.same_button)
        self.add_item(self.two_button)

    async def interaction_check(self, interaction) -> bool:
        if str(interaction.user.id) != self.owner:
            await interaction.response.send_message(render("panel_not_yours", self.lang), ephemeral=True)
            return False
        return True

    async def _same(self, interaction) -> None:
        await self._go(interaction, True)

    async def _two(self, interaction) -> None:
        await self._go(interaction, False)

    async def _go(self, interaction, same: bool) -> None:
        if self.used:
            await interaction.response.send_message(render("nb_used", self.lang), ephemeral=True)
            return
        self.used = True
        self.stop()
        from apps.discord_bot.combat_views import several_shots
        from apps.discord_bot.weapon_pick_views import PickedInteraction, _latest_roll, offer_add, pinned
        if self.pin is not None and pinned(self.db_path, self.owner, self.original, self.args.target_or_skill) != self.pin:
            await interaction.response.edit_message(       # batch 16, lane C1: changed since asked: nothing rolled
                content=f"⚠️ {render('b16c1_ask_gone', self.lang)}", view=None)
            return
        proxy = PickedInteraction(interaction, self.original, self.lang)
        before = _latest_roll(self.db_path, interaction.user.id)    # batch 16, lane C1: the shots this press makes
        await several_shots(self.db_path, proxy, dataclasses.replace(self.args, same_target=same), self.lang)
        await offer_add(self.db_path, proxy, before, self.lang)


__all__ = ["ReloadView", "SizeModal", "TargetView", "ask_targets", "empty_reply", "reload"]
