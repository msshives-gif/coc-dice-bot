"""Ammunition on Discord (cocbot.combat_ammo; docs/ROLLS.md "Ammunition").

An empty gun's refusal and the weapons page share Reload. Ask for a missing size, then how much to load,
and save both together. A shotgun's two shots (/check shots:2) first ask whether they
go at one target or at two (TargetView), then the shots are made as asked.
"""
from __future__ import annotations

import dataclasses
from functools import partial
from typing import NamedTuple, Optional

from engine.storage import builds
from engine.discord import announcer, sheet_receipts, attacks, delivery, replies, sheets, sheet_navigation, sheet_viewer
import discord

from engine.errors import CharacterError, InvalidState, StaleScreen
from engine.storage.connection import get_conn
from engine.storage import questions, requests
from cocbot.db import repo_investigators
from engine.text.i18n import Msg, label, localize, render
from cocbot.combat_ammo import EmptyGun, ShortGun
from cocbot import combat as C, combat_ammo as A
from cocbot.characters import sheet_edit, sheet_values
from engine.storage.one_tx import one_tx
from engine.discord.screen_tags import tag_form
from engine.table import audience, contracts
from engine.text import limits, refusals

WINDOW = 10 * 60                # the refusal's and the question's buttons stay this long


async def empty_reply(db_path: str, interaction, e: Exception, lang: str, *, player: object = None,
                      campaign_id: Optional[int] = None, hidden=False) -> bool:
    """When ``e`` is an empty gun's refusal: the refusal in words with Reload, privately; True. False otherwise.
    ``player`` and ``campaign_id``, a Keeper's roll for that player's investigator: the Keeper's Reload
    reloads it (the sheet's writer acting for the player, the Keeper's role read again at the press)."""
    if not isinstance(e, EmptyGun):
        return False
    with get_conn(db_path) as tx:
        owner = player if player is not None else interaction.user.id
        seat = campaign_id or A.reload_seat(tx, owner, interaction.channel_id, e.investigator_id)
        terms = A.reload_terms(tx, e.investigator_id, e.weapon_id)
        option = next((o for o in contracts.check_options(tx, e.investigator_id)
                       if o.key == f"reload_{e.weapon_id}"), None)
    data = dict(player=player, weapon_id=e.weapon_id, name=e.name, uses=e.uses, lang=lang, hidden=hidden,
                terms=terms, choices=list(option.choices) if option else [])
    prompt = attacks.Prompt.open(db_path, interaction, e.investigator_id, seat, "action", data, {}, WINDOW)
    view = ReloadView.restored(prompt)
    # too few rounds for the shots asked says what can be fired, and offers Reload too
    key = "fx17b_empty_uses" if e.uses else "b15a_empty_ask"
    text = localize(e.args[0], lang) if isinstance(e, ShortGun) else render(key, lang, weapon=e.name)
    if isinstance(e, ShortGun) and view.reload_button.disabled:
        text = render("b15a_short_full", lang, weapon=e.name, n=e.ammo)
    if e.listed:                                # picked from the list by the name of the sheet's own gun
        text += "\n" + render("b16c1_listed_is_sheet", lang, weapon=e.name)
    await replies.private(interaction, f"⚠️ {text}", view)
    return True


class SheetReload(NamedTuple):
    place: sheet_viewer.Place
    revision: int
    channel: int


class ReloadView(announcer.View):
    """Reload one sheet weapon, rechecking the presser and weapon at each step."""

    def __init__(self, db_path: str, owner: object, investigator_id: int, weapon_id: int, name: str, lang: str, *,
                 player: object = None, campaign_id: Optional[int] = None, uses: bool = False, sheet=None, prompt=None):
        super().__init__(timeout=WINDOW)
        self.prompt = prompt
        self.uses = uses
        self.sheet = sheet
        self.offered = None
        self.ammunition = None
        self.db_path, self.owner, self.investigator_id, self.weapon_id, self.name, self.lang = \
            db_path, str(owner), int(investigator_id), int(weapon_id), name, lang
        self.player, self.campaign_id = player, campaign_id       # a Keeper's Reload
        self.reload_button = discord.ui.Button(label=label("b15a_btn_reload", lang, limits.BUTTON_LABEL, weapon=name[:50]), emoji="🔄",
                                               style=discord.ButtonStyle.primary)
        self.reload_button.callback = self.ask  # type: ignore[assignment]
        if prompt:
            self.reload_button.custom_id = prompt.address("open")
            self.reload_button.disabled = not prompt.data["choices"]
        self.add_item(self.reload_button)

    @classmethod
    def restored(cls, prompt):
        data, q = prompt.data, prompt.ask
        view = cls(prompt.path, q.user, q.character, data["weapon_id"], data["name"], data["lang"],
                   player=data["player"], campaign_id=q.campaign, uses=data["uses"], prompt=prompt)
        if prompt.stage:
            view.offered = tuple(prompt.stage["offered"])
            view._choices(prompt.stage["capacity"], prompt.stage["loose"], prompt.stage["full"])
        return view

    async def submitted(self, it, key, value):
        if key != "size" or self.offered or self.prompt.data["terms"]["size"] is not None or len(value) > 3:
            return await replies.refuse(it, "gone", self.db_path)
        await self.ask(it, capacity=value.strip())

    async def interaction_check(self, interaction) -> bool:
        if self.sheet:
            return await sheet_viewer.allowed(interaction, int(self.owner), self.sheet.channel)
        return await replies.admit(interaction, audience.ACTOR,
                                   audience.About(actor=self.owner, channel=self.prompt.ask.channel, private=True),
                                   self.db_path, channel=True)

    def refresh(self, tx, it):
        owner = self.player or it.user.id
        inv = repo_investigators.get(tx, self.investigator_id)
        if (not inv or str(inv.owner_user_id) != str(owner)
                or self.campaign_id != A.reload_seat(tx, owner, it.channel_id, self.investigator_id)
                or self.player and not audience.is_gm(tx, self.campaign_id, it.user.id)):
            raise attacks.Withdrawn(Msg("b16c1_not_now", hero=inv.name if inv else "?"))
        terms = self.prompt.data["terms"]
        live = A.reload_terms(tx, self.investigator_id, self.weapon_id)
        if terms["ammo"] != live["ammo"]:
            raise attacks.Withdrawn(Msg("b15a_ammo_changed", n=live["ammo"] or "—"))
        if terms != live:
            raise InvalidState(refusals.message("changed"))
        if self.offered:
            return render("fx17b3_ask", self.lang, weapon=self.name, n=terms["ammo"] or "—", size=self.offered[1])
        return render(refusals.key("changed"), self.lang)

    def _step(self, it, capacity, count):
        """Return (message, next view), or None to ask for size. No writes until the last step."""
        from apps.discord_bot.play.combat.weapon_pick_views import acting_for
        rev = self.sheet.revision if self.sheet else None
        with get_conn(self.db_path) as conn, one_tx(conn) as tx:
            if self.prompt:
                self.prompt.check(tx, it)
                self.refresh(tx, it)
                if (count or 0) not in self.prompt.data["choices"]:
                    raise InvalidState(refusals.message("changed"))
            actor = acting_for(tx, builds.owner(it.user.id, self.investigator_id), self.investigator_id)
            svc = sheet_edit.SheetRestService(tx)
            if self.sheet:
                svc.investigators.check_current(actor, self.investigator_id, rev)
            live = next((w for w in sheet_values.load_weapons(tx, self.investigator_id) if w.id == self.weapon_id), None)
            if live is None:
                raise InvalidState(Msg("b1_weapon_gone"))
            size = A.reload_size(live)
            if live.name != self.name:
                raise InvalidState(Msg("fx17b3_changed"))
            if self.sheet:
                current = (live.ammo, size)
                blocked = A.reload_blocked(tx, live)
                if self.ammunition is not None and current != self.ammunition:
                    # Never rebind a live button to new numbers. A missing size or a one-step
                    # refill goes back to the sheet, where the player can start again.
                    if blocked or A.reload_mode(tx, live) == "refill" or size is None and capacity is None:
                        return render("action_changed", self.lang), None
                    fresh = ReloadView(self.db_path, self.owner, self.investigator_id, live.id, live.name,
                                       self.lang, sheet=self.sheet)
                    fresh.ammunition = current
                    proposed = None if size is not None else capacity
                    text, view = fresh._offer(tx, live, proposed, size or sheet_edit.clean_capacity(proposed))
                    return render("action_changed", self.lang) + "\n" + text, view
                if blocked:
                    raise InvalidState(blocked)
                self.ammunition = current
            if capacity is not None and size is not None:
                raise InvalidState(Msg("fx17b3_changed"))
            if size is None:
                self.uses = C.family(tx, live.skill_key) not in (C.FIREARM, C.BOW)
                if capacity is None:
                    if count is not None:
                        raise InvalidState(Msg("fx17b3_changed"))
                    return None
                size = sheet_edit.clean_capacity(capacity)
                if not size:
                    raise InvalidState(Msg("b15a_size_needed"))
            if not self.sheet or count is not None:
                A.check_load(live, size)
            mode = A.reload_mode(tx, live)
            identity = (live.skill_key, size, mode)
            if count is None and mode != "refill":
                return self._offer(tx, live, capacity, size)
            if count is not None and identity != self.offered:
                raise InvalidState(Msg("fx17b3_changed"))
            if self.prompt:
                sheet_receipts.guard_link(tx, it.channel_id)
                if self.prompt.data.get("hidden"):
                    requests.typed(None, quiet=True)
                    sheet_receipts.private_only()
            loaded = svc.reload_weapon(actor, self.investigator_id, live.id, capacity, expect_rev=rev, add=count or None)
            text = render("con1d_penalty" if count == 1 else "kp_applied", self.lang)
            if self.prompt:
                receipt = render("b15a_loaded", self.lang, weapon=live.name, before=live.ammo or "—", after=loaded.ammo)
                self.prompt.finish(tx, it, "applied", receipt)
                if self.prompt.data.get("hidden"):
                    text += "\n" + receipt
            return text, None

    def _offer(self, tx, live, capacity, size):
        if not size:
            raise InvalidState(Msg("b15a_size_needed"))
        before = C.plain_ammo(live.ammo)
        if before is not None and before > size:
            A.check_load(live, size)
        mode = A.reload_mode(tx, live)
        self.offered = (live.skill_key, size, mode)
        loose, full = mode == "loose" and before is not None, before is not None and before >= size
        if self.prompt:
            stage = dict(offered=self.offered, capacity=capacity, loose=loose, full=full)
            view = ReloadView.restored(self.prompt.advance(tx, stage))
        else:
            self._choices(capacity, loose, full)
            view = self
        return render("fx17b3_ask", self.lang, weapon=live.name, n=live.ammo or "—", size=size), view

    def _choices(self, capacity, loose: bool, full: bool) -> None:
        self.clear_items()
        for n, key in enumerate(("fx17b3_full", "fx17b3_one", "fx17b3_two")):
            if n and not loose:
                continue
            button = discord.ui.Button(label=label(key, self.lang, limits.BUTTON_LABEL), disabled=full,
                                       style=discord.ButtonStyle.secondary)
            if self.prompt:
                if n not in self.prompt.data["choices"]:
                    continue
                button.custom_id = self.prompt.address(f"load{n}")
            button.callback = partial(self.ask, capacity=capacity, count=n)
            self.add_item(button)
        if self.sheet:
            back = discord.ui.Button(label=label("b1_btn_back", self.lang, limits.BUTTON_LABEL))
            back.callback = self._back
            self.add_item(back)

    async def _back(self, interaction):
        if not await self.interaction_check(interaction):
            return
        self.stop()
        await sheets.show(interaction, self.investigator_id, key="rows", place=self.sheet.place)

    async def _attack(self, it, capacity, count):
        if capacity is None and count is None and self.prompt.data["terms"]["size"] is None:
            # Opening a form must be the first response. This read takes no message lock.
            self._step(it, capacity, count)
            return await it.response.send_modal(SizeModal(self))
        async with delivery.card_edit(it, self.db_path, it.channel_id):
            text, view = self._step(it, capacity, count)
            self.stop()
            if getattr(it, "message", None) is None:
                await replies.private(it, text, view)
            else:
                await replies.edit_private(it, text, view, fallback=True)
            if view is None and not self.prompt.data.get("hidden"):
                await announcer.deliver(self.db_path, it=it)

    async def ask(self, interaction, *, capacity=None, count=None) -> None:
        if not await self.interaction_check(interaction):
            return
        if not self.prompt and (self.is_finished() or (self.offered is not None and count is None)):
            await replies.refuse(interaction, "used", self.db_path)
            return
        try:
            if self.prompt:
                return await self._attack(interaction, capacity, count)
            result = self._step(interaction, capacity, count)
        except StaleScreen:
            self.stop()
            _, view = sheets.draw(interaction, self.investigator_id, "rows", place=self.sheet.place)
            await replies.screen(interaction, render("action_changed", self.lang), view)
            return
        except CharacterError as e:
            if self.prompt:
                return await self.prompt.recover(interaction, e)
            await replies.reply_error(interaction, e, self.db_path)
            return
        if result is None:
            await interaction.response.send_modal(SizeModal(self))
            return
        text, view = result
        if view and self.sheet:
            if view is not self:
                self.stop()
            sheet_navigation.tag(view, interaction, "sec", self.investigator_id, 0, self.sheet.place)
        if view is None:
            self.stop()
            if self.sheet:
                _, view = sheets.draw(interaction, self.investigator_id, "rows", place=self.sheet.place)
                await replies.screen(interaction, text, view)
                return
        if getattr(interaction, "message", None) is not None or self.sheet:
            await replies.update(interaction, content=text, view=view)
        else:
            await replies.private(interaction, text, view)


class SizeModal(announcer.Modal):
    """The magazine's size, asked once (stored with the weapon), then the reload."""

    def __init__(self, parent):
        super().__init__(title=label("fx18p_refill" if parent.uses else "b15a_size_title", parent.lang,
                                     limits.FORM_TITLE, weapon=parent.name[:30]))
        self.parent = parent
        if parent.sheet:
            tag_form(self, parent)
        field = "fx18p_size" if parent.uses else "b15a_size_field"
        self.size = self.add_text(label(field, parent.lang, limits.FORM_LABEL), required=True, max_length=3,
                                  placeholder=label("b15a_size_ph", parent.lang, limits.FORM_HINT))

        if parent.sheet:
            self.size.custom_id = "again:link:reload"
        if parent.prompt:
            self.custom_id = parent.prompt.address("size")
            self.size.custom_id = "size"

    async def on_submit(self, interaction) -> None:
        await self.parent.ask(interaction, capacity=str(self.size.value or "").strip())


# --- a shotgun's two shots: one target or two ------------------------------------------------------------------

async def ask_targets(db_path: str, interaction, args, lang: str) -> None:
    from apps.discord_bot.play.combat.weapon_pick_views import pinned
    pin = pinned(db_path, interaction.user.id, interaction, args.target_or_skill)
    with get_conn(db_path) as db, one_tx(db) as tx:
        parent = questions.handoff(tx, None)
    view = TargetView(db_path, interaction, args, lang, pin, parent)
    await replies.private(interaction, render("b15a_targets_ask", lang), view)


class TargetView(announcer.View):
    """Both shots at one target (no penalty die; both hits to one participant) or at two (the second shot with a
    penalty die; each hit applied on its own). Answered once; nothing is rolled before."""

    def __init__(self, db_path, original, args, lang, pin, parent):
        super().__init__(timeout=WINDOW)
        self.db_path, self.original, self.args, self.lang = db_path, original, args, lang
        self.pin, self.parent = pin, parent
        self.owner = str(original.user.id)
        self.used = False
        self.same_button = discord.ui.Button(label=label("b15a_btn_same", lang, limits.BUTTON_LABEL), emoji="🎯",
                                             style=discord.ButtonStyle.primary)
        self.same_button.callback = self._same  # type: ignore[assignment]
        self.two_button = discord.ui.Button(label=label("b15a_btn_two", lang, limits.BUTTON_LABEL), emoji="↔️",
                                            style=discord.ButtonStyle.secondary)
        self.two_button.callback = self._two  # type: ignore[assignment]
        self.same_button.custom_id = f"weapon:same:{original.id}:{self.owner}"
        self.two_button.custom_id = f"weapon:two:{original.id}:{self.owner}"
        self.add_item(self.same_button)
        self.add_item(self.two_button)

    async def interaction_check(self, interaction) -> bool:
        return await replies.admit(interaction, audience.ACTOR,
                                   audience.About(actor=self.owner, channel=self.original.channel_id, private=True),
                                   self.db_path, channel=True)

    async def _same(self, interaction) -> None:
        await self._go(interaction, True)

    async def _two(self, interaction) -> None:
        await self._go(interaction, False)

    async def _go(self, interaction, same: bool) -> None:
        from apps.discord_bot.play.combat.shot_sets import several_shots
        from apps.discord_bot.play.combat.weapon_pick_views import PickedInteraction, offer_add_for, pinned
        from cocbot.rolls.service import RollService
        if self.used:
            return await replies.refuse(interaction, "used", self.db_path)
        self.used = True
        self.stop()
        if pinned(self.db_path, self.owner, interaction, self.args.target_or_skill) != self.pin:
            async with delivery.card_edit(interaction, self.db_path, interaction.channel_id):
                await replies.edit_private(interaction, render("b16c1_ask_gone", self.lang), fallback=True)
            return
        with get_conn(self.db_path) as tx:
            sheet_receipts.guard_link(tx, interaction.channel_id)
        requests.current.get().option_parent = self.parent

        async def close(**fields):
            async with delivery.card_edit(interaction, self.db_path, interaction.channel_id) as edit:
                return await edit(**fields)

        proxy = PickedInteraction(interaction, self.original, self.lang, edit=close, path=self.db_path)
        number = await several_shots(self.db_path, proxy, dataclasses.replace(self.args, same_target=same), self.lang)
        if number:
            with get_conn(self.db_path) as tx:
                roll = RollService(tx)._get(number)
            await offer_add_for(self.db_path, proxy, roll, self.lang)


__all__ = ["ReloadView", "SizeModal", "TargetView", "ask_targets", "empty_reply"]
