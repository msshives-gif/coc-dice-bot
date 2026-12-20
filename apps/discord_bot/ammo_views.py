"""Batch 15, lane A: ammunition on Discord (cocbot.combat_ammo; docs/ROLLS.md "Ammunition").

An empty gun's refusal and the weapons page share Reload. Ask for a missing size, then how much to load,
and save both together. A shotgun's two shots (/check shots:2) first ask whether they
go at one target or at two (TargetView), then the shots are made as asked.
"""
from __future__ import annotations

import dataclasses
import logging
from functools import partial
from typing import Optional

import discord

from cocbot.characters.service import CharacterError, InvalidState, StaleScreen
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render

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


class ReloadView(discord.ui.View):
    """Reload one sheet weapon, rechecking the presser and weapon at each step."""

    def __init__(self, db_path: str, owner: object, investigator_id: int, weapon_id: int, name: str, lang: str, *,
                 player: object = None, campaign_id: Optional[int] = None, uses: bool = False, sheet=None):
        super().__init__(timeout=WINDOW)
        self.uses = uses
        self.sheet = sheet
        self.offered = None
        self.db_path, self.owner, self.investigator_id, self.weapon_id, self.name, self.lang = \
            db_path, str(owner), int(investigator_id), int(weapon_id), name, lang
        self.player, self.campaign_id = player, campaign_id       # fix run FX15W, W-6: a Keeper's Reload
        self.reload_button = discord.ui.Button(label=label("b15a_btn_reload", lang, 80, weapon=name[:50]), emoji="🔄",
                                               style=discord.ButtonStyle.primary)
        self.reload_button.callback = self.ask  # type: ignore[assignment]
        self.add_item(self.reload_button)

    async def interaction_check(self, interaction) -> bool:
        if str(interaction.user.id) != self.owner:
            await interaction.response.send_message(render("panel_not_yours", self.lang), ephemeral=True)
            return False
        return True

    def _step(self, presser, capacity, count):
        """Return (message, next view), or None to ask for size. No writes until the last step."""
        from apps.discord_bot.weapon_pick_views import acting_for
        from cocbot import combat as C, combat_ammo as A
        from cocbot.characters import sheet_rest as sr
        from cocbot.pulp.one_tx import one_tx
        rev = self.sheet.rev if self.sheet else None
        with get_conn(self.db_path) as conn, one_tx(conn) as tx:
            actor = acting_for(tx, presser, self.investigator_id)
            svc = sr.SheetRestService(tx)
            if self.sheet:
                svc.investigators.check_current(actor, self.investigator_id, rev)
            live = next((w for w in sr.load_weapons(tx, self.investigator_id) if w.id == self.weapon_id), None)
            if live is None:
                raise InvalidState(Msg("b1_weapon_gone"))
            size = A.reload_size(live)
            if live.name != self.name or (capacity is not None and size is not None):
                raise InvalidState(Msg("fx17b3_changed"))
            if size is None:
                self.uses = C.family(tx, live.skill_key) not in (C.FIREARM, C.BOW)
                if capacity is None:
                    if count is not None:
                        raise InvalidState(Msg("fx17b3_changed"))
                    return None
                size = sr.clean_capacity(capacity)
                if not size:
                    raise InvalidState(Msg("b15a_size_needed"))
            mode = A.reload_mode(tx, live)
            before = C.plain_ammo(live.ammo)
            identity = (live.skill_key, size, mode)
            if count is None and mode != "refill":
                self.offered = identity
                self._choices(capacity, mode == "loose" and before is not None, before is not None and before >= size)
                return render("fx17b3_ask", self.lang, weapon=live.name, n=live.ammo or "—", size=size), self
            if count is not None and identity != self.offered:
                raise InvalidState(Msg("fx17b3_changed"))
            w = svc.reload_weapon(actor, self.investigator_id, live.id, capacity, expect_rev=rev, add=count or None)
            if mode == "refill":
                uses = self.uses or C.family(tx, w.skill_key) not in (C.FIREARM, C.BOW)
                return render("fx17b_refill" if uses else "b15a_reloaded", self.lang, weapon=w.name, n=w.ammo), None
            if count:
                return render("fx18p_one" if count == 1 else "fx17b3_added", self.lang,
                              weapon=w.name, added=int(w.ammo) - before,
                              n=w.ammo, size=size), None
            return render("fx17b3_filled", self.lang, weapon=w.name, n=w.ammo), None

    def _choices(self, capacity, loose: bool, full: bool) -> None:
        self.clear_items()
        for n, key in enumerate(("fx17b3_full", "fx17b3_one", "fx17b3_two")):
            if n and not loose:
                continue
            button = discord.ui.Button(label=label(key, self.lang, 80), disabled=bool(n and full),
                                       style=discord.ButtonStyle.primary)
            button.callback = partial(self.ask, capacity=capacity, count=n)
            self.add_item(button)
        if self.sheet:
            back = discord.ui.Button(label=label("b1_btn_back", self.lang, 80))
            back.callback = self._back
            self.add_item(back)

    async def _back(self, interaction):
        self.stop()
        embed, view = self.sheet.redraw()
        await interaction.response.edit_message(content=None, embed=embed, view=view)

    async def ask(self, interaction, *, capacity=None, count=None) -> None:
        if not await self.interaction_check(interaction):
            return
        if self.is_finished() or (self.offered is not None and count is None):
            await _send(interaction, render("nb_used", self.lang))
            return
        try:
            result = self._step(interaction.user.id, capacity, count)
        except StaleScreen:
            from apps.discord_bot.views import show_stale
            self.stop()
            await show_stale(interaction, self.sheet.ctx, self.investigator_id, self.sheet.redraw)
            return
        except CharacterError as e:
            await _send(interaction, f"⚠️ {localize(e.args[0] if e.args else e, self.lang)}")
            return
        if result is None:
            await interaction.response.send_modal(SizeModal(self))
            return
        text, view = result
        if view is None:
            self.stop()
            if self.sheet:
                embed, view = self.sheet.redraw()
                embed.set_author(name=text)
                await interaction.response.edit_message(content=None, embed=embed, view=view)
                return
        if getattr(interaction, "message", None) is not None or self.sheet:
            await interaction.response.edit_message(content=text, view=view)
        else:
            await _send(interaction, text, view)


class SizeModal(discord.ui.Modal):
    """The magazine's size, asked once (stored with the weapon), then the reload."""

    def __init__(self, parent):
        super().__init__(title=label("fx18p_refill" if parent.uses else "b15a_size_title", parent.lang,
                                     45, weapon=parent.name[:30]))
        self.parent = parent
        field = "fx18p_size" if parent.uses else "b15a_size_field"
        self.size = discord.ui.TextInput(label=label(field, parent.lang, 45), required=True, max_length=3,
                                         placeholder=label("b15a_size_ph", parent.lang, 100))
        self.add_item(self.size)

    async def on_submit(self, interaction) -> None:
        await self.parent.ask(interaction, capacity=str(self.size.value or "").strip())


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


__all__ = ["ReloadView", "SizeModal", "TargetView", "ask_targets", "empty_reply"]
