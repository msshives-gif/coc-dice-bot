"""Batch 15, lane W: the weapon pick before a weapon-skill roll (cocbot.combat_pick; docs/ROLLS.md "Combat").

Every start of a participant's or a personal investigator's weapon-skill roll (/check, an opposed roll's start and its
answer, several shots, automatic fire; a Keeper's request rolls with the pick made at /check) runs through picking():
when the roll's options name no weapon, the roller is first asked privately which weapon (the sheet's weapons for
the skill, unarmed for Brawl, "From the full list…" (searchable), "No weapon" behind a warning), and the roll is made
and posted only once it is answered. An unanswered question rolls nothing and writes nothing. After a roll made with
a list weapon that is not on the roller's sheet, the roller is asked once, privately, whether to add it.
"""
from __future__ import annotations

import dataclasses
import logging
from typing import Awaitable, Callable, List, Optional

import discord

from cocbot import combat_pick as P
from cocbot import weapon_list as WL
from cocbot.campaigns.modern import weapons_on
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render

log = logging.getLogger(__name__)

PICK_WINDOW = 10 * 60           # the question stays open this long; unanswered, nothing is rolled
LIST_SHOWN = 25                 # a select's options

Go = Callable[[object, object], Awaitable[None]]


class _PickedResponse:
    """The pick's answer standing in for the command's own first response: its first message closes the private
    question and goes out as a follow-up (public unless it is sent private), as press_damage's chooser did."""

    def __init__(self, inner, lang: str):
        self._inner, self._lang, self._done = inner, lang, False

    def is_done(self) -> bool:
        return self._done

    async def send_message(self, content=None, **kw):
        self._done = True
        await self._inner.response.edit_message(content=render("b15w_rolled", self._lang), embed=None, view=None)
        kw = {k: v for k, v in kw.items() if not (k in ("view", "embed") and v is None)}
        return await self._inner.followup.send(content, wait=True, **kw)

    async def send_modal(self, modal):          # pragma: no cover - no roll path opens a form at its first answer
        raise RuntimeError("a form cannot follow the weapon pick")

    async def defer(self, *a, **k) -> None:
        self._done = True
        await self._inner.response.edit_message(content=render("b15w_rolled", self._lang), view=None)


class PickedInteraction:
    """The command's interaction as the roll path sees it after the pick: the presser's user and the original
    command's id (the roll's request id), place and options; its first answer as _PickedResponse."""

    def __init__(self, inner, original, lang: str):
        self._inner = inner
        self.response = _PickedResponse(inner, lang)
        self.followup = inner.followup
        self.user = inner.user
        self.id = getattr(original, "id", None)
        self.guild_id = getattr(original, "guild_id", None)
        self.channel_id = getattr(original, "channel_id", None)
        self.locale = getattr(inner, "locale", None)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def pinned(db_path: str, roller: object, original, subject: str) -> tuple:
    """Batch 16, lane C1: (campaign id or None, investigator id or None) the roller's roll of ``subject`` would be made
    for here now (the plan /check makes); (None, None) when it cannot be made."""
    from cocbot.campaigns.checks import plan_check
    try:
        with get_conn(db_path) as conn:
            plan = plan_check(conn, roller, getattr(original, "guild_id", None), getattr(original, "channel_id", None),
                              subject)
    except Exception:                                   # noqa: BLE001 - not rollable now: nothing matches
        return None, None
    return _pin_of(plan)


def _pin_of(plan) -> tuple:
    """(the campaign the roll is made in, by the roller's playing context: None for a personal roll; the
    investigator)."""
    ctx, inv = getattr(plan, "context", None), plan.target.investigator
    camp = getattr(ctx, "campaign", None) if ctx is not None else None
    return (None if camp is None else int(camp.id)), (None if inv is None else int(inv.id))


def _latest_roll(db_path: str, user_id: object) -> int:
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT max(roll_id) FROM rolls WHERE user_id=?", (str(user_id),)).fetchone()
    return int(r[0] or 0)


async def picking(db_path: str, interaction, args, lang: str, go: Go) -> Optional["PickView"]:
    """W-1: go(interaction, args) makes and posts the roll; a weapon-skill roll with no weapon picked or named raises
    PickNeeded there (nothing rolled), and the question is asked first, go running again with the pick. Then W-4.
    Returns the question when one was asked (fix FX15P: a party prompt holds it), else None."""
    from apps.discord_bot.roll_views import PickNeeded
    before = _latest_roll(db_path, interaction.user.id)
    try:
        await go(interaction, args)
    except PickNeeded as need:
        view = PickView(db_path, interaction, need.plan, args, lang, go, before)
        await interaction.response.send_message(view.text(), view=view, ephemeral=True)
        return view
    await offer_add(db_path, interaction, before, lang)
    return None


def _skill_name(conn, key: str, lang: str) -> str:
    from cocbot.i18n import skill_names
    return skill_names(conn, lang).get(key, key)


class PickView(discord.ui.View):
    """The private question (W-1): one select (the sheet's weapons, Unarmed, From the full list…, No weapon); the
    list (a select of the weapons for the skill, or of a search, with Search and Back); No weapon's warning (Roll
    without a weapon, Back). Each answer is taken once."""

    def __init__(self, db_path: str, interaction, plan, args, lang: str, go: Go, before: int):
        super().__init__(timeout=PICK_WINDOW)
        inv = plan.target.investigator
        self.db_path, self.original, self.args, self.lang, self.go, self.before = \
            db_path, interaction, args, lang, go, before
        self.owner = str(interaction.user.id)
        self.skill, self.skill_label, self.hero = plan.target.key, plan.target.label, inv.name
        self.investigator_id, self.ruleset = inv.id, getattr(inv, "ruleset", None)
        # batch 16, lane C1: the roll this question was opened for (that investigator, in that campaign or none)
        self.roller = inv.owner_user_id
        self.pin = _pin_of(plan)
        self.used = False
        self.mode, self.query, self.offset = "main", None, 0
        with get_conn(db_path) as conn:
            self.sheet = P.sheet_weapons(conn, self.investigator_id, self.skill)
        self.select = self.list_select = self.search_button = self.back_button = self.none_button = None
        self._draw()

    # --- drawing ---------------------------------------------------------------------------------------------
    def text(self) -> str:
        if self.mode == "none":
            return render("b15w_none_warn", self.lang, hero=self.hero)
        if self.mode == "list":
            found = self._found()
            if self.query:
                if not found and WL.search(self.query):
                    return render("fx17b2_modern", self.lang)
                return render("b15w_list_search", self.lang, query=self.query[:60], n=len(found))
            return render("b15w_list_head", self.lang, skill=self.skill_label, n=len(found))
        return render("b15w_ask", self.lang, hero=self.hero, skill=self.skill_label)

    def _found(self) -> List[dict]:
        entries = WL.search(self.query) if self.query else P.list_for_skill(self.skill, self.ruleset)
        with get_conn(self.db_path) as conn:
            return WL.available(entries, weapons_on(conn, self.pin[0], self.investigator_id), self.ruleset)

    async def _more(self, interaction):
        self.offset += LIST_SHOWN
        self._draw()
        await interaction.response.edit_message(content=self.text(), view=self)

    def _draw(self) -> None:
        self.clear_items()
        lang = self.lang
        if self.mode == "main":
            opts = [discord.SelectOption(label=w.name[:100], value=f"{P.SHEET_PREFIX}{w.id}",
                                         description=(w.damage or "—")[:100]) for w in self.sheet[:21]]
            if P.unarmed_allowed(self.skill):
                opts.append(discord.SelectOption(label=label("b15w_opt_unarmed", lang, 100), value=P.UNARMED,
                                                 description="1D3 + DB"))
            opts.append(discord.SelectOption(label=label("b15w_opt_list", lang, 100), value="list", emoji="📜"))
            opts.append(discord.SelectOption(label=label("b15w_opt_none", lang, 100), value=P.NONE, emoji="🚫"))
            self.select = discord.ui.Select(placeholder=label("b15w_pick_ph", lang, 150), options=opts, row=0)
            self.select.callback = self._main  # type: ignore[assignment]
            self.add_item(self.select)
            return
        if self.mode == "list":
            all_found = self._found()
            if self.offset >= len(all_found):
                self.offset = 0
            found = all_found[self.offset:self.offset + LIST_SHOWN]
            if len(all_found) > LIST_SHOWN:
                more = discord.ui.Button(label=label("fx17b2_more", lang, 80), row=1)
                more.callback = self._more
                self.add_item(more)
            if found:
                from apps.discord_bot.weapon_list_views import _option
                self.list_select = discord.ui.Select(placeholder=label("b15w_list_ph", lang, 150), row=0,
                                                     options=[_option(w, lang, self.ruleset) for w in found])
                self.list_select.callback = self._listed  # type: ignore[assignment]
                self.add_item(self.list_select)
            self.search_button = discord.ui.Button(label=label("sw_d_btn_search", lang, 80), emoji="🔎", row=1,
                                                   style=discord.ButtonStyle.primary)
            self.search_button.callback = self._search  # type: ignore[assignment]
            self.add_item(self.search_button)
        else:
            self.none_button = discord.ui.Button(label=label("b15w_btn_none", lang, 80), emoji="🚫", row=1,
                                                 style=discord.ButtonStyle.danger)
            self.none_button.callback = self._none  # type: ignore[assignment]
            self.add_item(self.none_button)
        self.back_button = discord.ui.Button(label=label("b1_btn_back", lang, 80), emoji="⬅️", row=1,
                                             style=discord.ButtonStyle.secondary)
        self.back_button.callback = self._back  # type: ignore[assignment]
        self.add_item(self.back_button)

    async def _show(self, interaction, mode: str, query: Optional[str] = None) -> None:
        self.mode, self.query, self.offset = mode, query, 0
        self._draw()
        await interaction.response.edit_message(content=self.text(), view=self)

    # --- answers ---------------------------------------------------------------------------------------------
    async def interaction_check(self, interaction) -> bool:
        if str(interaction.user.id) != self.owner:
            await interaction.response.send_message(render("panel_not_yours", self.lang), ephemeral=True)
            return False
        return True

    async def _main(self, interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if not values:
            return
        v = values[0]
        if v == "list":
            await self._show(interaction, "list")
        elif v == P.NONE:
            await self._show(interaction, "none")
        elif v == P.UNARMED:
            await self._picked(interaction, P.Pick(P.UNARMED, "", skill=self.skill, damage="1D3+DB"))
        else:
            w = next((w for w in self.sheet if f"{P.SHEET_PREFIX}{w.id}" == v), None)
            if w is not None:
                await self._picked(interaction, P.from_sheet(w))

    async def _listed(self, interaction) -> None:
        values = getattr(self.list_select, "values", None) or []
        entry = WL.get(values[0]) if values else None
        if entry is None:
            return
        try:
            with get_conn(self.db_path) as conn:
                WL.require(entry, weapons_on(conn, self.pin[0], self.investigator_id), self.ruleset)
            P.check_list_skill(entry, self.ruleset, self.skill)
        except CharacterError as e:                     # W-1: refused in words naming the skill to roll
            await interaction.response.send_message(f"⚠️ {localize(e.args[0], self.lang)}", ephemeral=True)
            return
        with get_conn(self.db_path) as conn:            # batch 16, lane C1: a list weapon the sheet holds is the sheet's
            pick = P.from_list_or_sheet(conn, self.investigator_id, entry, self.ruleset, self.lang)
        await self._picked(interaction, pick)

    async def _search(self, interaction) -> None:
        await interaction.response.send_modal(PickSearchModal(self))

    async def _none(self, interaction) -> None:
        await self._picked(interaction, P.Pick(P.NONE))

    async def _back(self, interaction) -> None:
        await self._show(interaction, "main")

    async def _picked(self, interaction, pick: P.Pick) -> None:
        if self.used:
            await interaction.response.send_message(render("nb_used", self.lang), ephemeral=True)
            return
        if pinned(self.db_path, self.roller, self.original, self.args.target_or_skill) != self.pin:
            # batch 16, lane C1: the investigator or the campaign changed since the question was asked: nothing rolled
            self.used = True
            self.stop()
            await interaction.response.edit_message(
                content=f"⚠️ {render('b16c1_pick_gone', self.lang, hero=self.hero)}", view=None)
            return
        if pick.source == P.SHEET:                      # fix run FX15W, W-2: the row as it is now, before anything
            with get_conn(self.db_path) as conn:
                self.sheet = P.sheet_weapons(conn, self.investigator_id, self.skill)
            live = next((w for w in self.sheet if w.id == pick.weapon_id), None)
            if not P.same_weapon(pick, live):           # edited or gone since the question was drawn: asked again
                self.mode, self.query = "main", None
                self._draw()
                await interaction.response.edit_message(
                    content=f"⚠️ {render('fx15w_weapon_changed', self.lang, weapon=pick.name)}\n{self.text()}", view=self)
                return
        self.used = True
        self.stop()
        proxy = PickedInteraction(interaction, self.original, self.lang)
        before = _latest_roll(self.db_path, interaction.user.id)    # batch 16, lane C1: the roll this answer makes
        await self.go(proxy, dataclasses.replace(self.args, pick=pick))
        await offer_add(self.db_path, proxy, before, self.lang)


class PickSearchModal(discord.ui.Modal):
    """A weapon's name, or part of one, in English or Chinese (the weapons list's search)."""

    def __init__(self, parent: PickView):
        super().__init__(title=label("sw_d_search_title", parent.lang, 45))
        self.parent = parent
        self.text_input = discord.ui.TextInput(label=label("sw_d_search_label", parent.lang, 45), required=True,
                                               max_length=60, placeholder=label("sw_d_search_ph", parent.lang, 100))
        self.add_item(self.text_input)

    async def on_submit(self, interaction) -> None:
        await self.parent._show(interaction, "list", str(self.text_input.value or "").strip() or None)


def acting_for(conn, presser: object, investigator_id: int) -> object:
    """Batch 16, lane C1: whom a press that writes to this investigator's sheet acts as, read at the press: the presser
    when they own it; its owner when the presser is a Keeper (or assistant) of a campaign it is active in now. Anyone
    else is refused in words (InvalidState) and nothing is written."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.characters.service import InvalidState
    from cocbot.db import repo_investigators
    from cocbot.i18n import Msg
    inv = repo_investigators.get(conn, int(investigator_id))
    if inv is not None and str(inv.owner_user_id) == str(presser):
        return presser
    if inv is not None:
        rows = conn.execute("SELECT campaign_id FROM campaign_investigators WHERE investigator_id=? AND status='active'",
                            (int(investigator_id),)).fetchall()
        for (cid,) in rows:
            try:
                CampaignService(conn).require_keeper(presser, int(cid))
                return inv.owner_user_id
            except CharacterError:
                continue
    raise InvalidState(Msg("b16c1_not_now", hero=inv.name if inv is not None else "?"))


# --- W-4: a list weapon not on the sheet ---------------------------------------------------------------------

async def offer_add(db_path: str, interaction, before: int, lang: str) -> None:
    """After the roll is posted: when the roller's first roll since ``before`` was made with a list weapon for an
    investigator of theirs that has no weapon of that name for that skill, the private question whether to add it
    (once per roll). Nothing otherwise."""
    from cocbot.rolls.service import RollService
    try:
        with get_conn(db_path) as conn:
            r = conn.execute("SELECT min(roll_id) FROM rolls WHERE user_id=? AND roll_id>?",
                             (str(interaction.user.id), int(before))).fetchone()
            roll = RollService(conn)._get(int(r[0])) if r and r[0] is not None else None
    except Exception:                                   # noqa: BLE001 - the roll stands whatever happens here
        log.warning("Could not read a roll for the add-to-sheet question", exc_info=True)
        return
    await offer_add_for(db_path, interaction, roll, lang)


async def offer_add_for(db_path: str, interaction, roll, lang: str, *, player: object = None,
                        campaign_id: Optional[int] = None) -> None:
    """W-4's question for one roll. Fix run FX15W, W-6: with player and campaign_id, a Keeper's roll for that player's
    investigator: asked of the Keeper, whose Add writes to the player's sheet (the Keeper's role read again)."""
    from cocbot.db import repo_investigators
    owner = str(player) if player is not None else str(interaction.user.id)
    try:
        if roll is None or roll.investigator_id is None:
            return
        with get_conn(db_path) as conn:
            pick = P.of_roll(conn, roll.id)
            if pick is None or pick.source != P.LIST or WL.get(pick.list_id or "") is None:
                return
            inv = repo_investigators.get(conn, int(roll.investigator_id))
            from cocbot.combat_ammo import sheet_pick       # fix run FX16 A, FA-3: the name test the pick uses
            if inv is None or str(inv.owner_user_id) != owner or P.on_sheet(conn, inv.id, pick) \
                    or sheet_pick(conn, inv.id, pick) is not None:
                return
    except Exception:                                   # noqa: BLE001 - the roll stands whatever happens here
        log.warning("Could not read a roll for the add-to-sheet question", exc_info=True)
        return
    view = AddView(db_path, interaction.user.id, inv.id, inv.name, pick, lang, player=player, campaign_id=campaign_id,
                   roll_id=int(roll.id))
    try:
        await interaction.followup.send(render("b15w_add_ask", lang, weapon=pick.name, hero=inv.name), view=view,
                                        ephemeral=True)
    except discord.HTTPException:                       # the roll is posted; the question is only a convenience
        log.warning("Could not ask to add %s to the sheet", pick.name)


class AddView(discord.ui.View):
    """W-4: Add to the sheet (the weapons list's own writer: SheetRestService.add_weapon with weapon_list.sheet_fields)
    or Not now; answered once."""

    def __init__(self, db_path: str, user_id: object, investigator_id: int, hero: str, pick: P.Pick, lang: str, *,
                 player: object = None, campaign_id: Optional[int] = None, roll_id: Optional[int] = None):
        super().__init__(timeout=PICK_WINDOW)
        self.roll_id = roll_id                  # batch 16, lane C1: the attack the offer follows (its rounds fired)
        self.db_path, self.owner, self.investigator_id, self.hero, self.pick, self.lang = \
            db_path, str(user_id), investigator_id, hero, pick, lang
        self.player, self.campaign_id = player, campaign_id       # fix run FX15W, W-6: a Keeper's Add
        self.used = False
        self.yes_button = discord.ui.Button(label=label("b15w_btn_add", lang, 80), emoji="✅",
                                            style=discord.ButtonStyle.success)
        self.yes_button.callback = self._yes  # type: ignore[assignment]
        self.no_button = discord.ui.Button(label=label("b15w_btn_no_add", lang, 80),
                                           style=discord.ButtonStyle.secondary)
        self.no_button.callback = self._no  # type: ignore[assignment]
        self.add_item(self.yes_button)
        self.add_item(self.no_button)

    async def interaction_check(self, interaction) -> bool:
        if str(interaction.user.id) != self.owner:
            await interaction.response.send_message(render("panel_not_yours", self.lang), ephemeral=True)
            return False
        return True

    async def _yes(self, interaction) -> None:
        if self.used:
            await interaction.response.send_message(render("nb_used", self.lang), ephemeral=True)
            return
        self.used = True
        from cocbot import combat as C
        from cocbot import combat_ammo as A
        from cocbot.characters.sheet_rest import SheetRestService
        from cocbot.db import repo_investigators
        from cocbot.pulp.one_tx import one_tx
        entry = WL.get(self.pick.list_id or "")
        try:
            with get_conn(self.db_path) as conn, one_tx(conn) as tx:     # batch 16, lane C1: read and write as one
                actor = acting_for(tx, interaction.user.id, self.investigator_id)   # who may act, read at the press
                inv = repo_investigators.get(tx, self.investigator_id)
                from cocbot.rolls.service import RollService
                roll = RollService(tx)._get(self.roll_id) if self.roll_id is not None else None
                cid = roll.campaign_id if roll and roll.investigator_id == self.investigator_id else None
                WL.require(entry, weapons_on(tx, cid, self.investigator_id), getattr(inv, "ruleset", None))
                fields = WL.sheet_fields(entry, getattr(inv, "ruleset", None), self.lang)
                # Numeric ammo counts down even above the Reload column's limit (Minigun).
                size = fields.get("ammo_capacity") or C.plain_ammo(fields.get("ammo"))
                family = C.family(tx, self.pick.skill)
                left = None
                fired = 0
                there = A.sheet_pick(tx, self.investigator_id, self.pick)       # FX16 A, FA-3: read the sheet again
                # A sheet count entered since the roll can exist even when the list gives no capacity.
                got = A.counted(tx, self.investigator_id, there)
                new_count = there is None and size is not None and A.keeps_count(family, size, self.pick.skill)
                if self.roll_id is not None and (got or new_count) and not A.round_counted(tx, int(self.roll_id)):
                    fired = A.rounds_fired(tx, int(self.roll_id))   # FX16 A, FA-2: counted at the press
                if there is not None:
                    live = got[0] if got is not None else P.live_weapon(tx, self.investigator_id, there)
                    if got is not None and fired and got[1] > 0:
                        before, left = A.take_fired(tx, int(self.roll_id), live, fired)  # type: ignore[arg-type]
                        text = render("fx16a_add_there_taken", self.lang, weapon=live.name, hero=self.hero,
                                      before=before, after=left, fired=fired)
                    elif got is not None and fired:             # it shows none left: nothing to take
                        text = render("fx16a_add_there_empty", self.lang, weapon=live.name, hero=self.hero,
                                      fired=fired)
                    else:
                        text = render("fx16a_add_there", self.lang, weapon=live.name, hero=self.hero)
                else:
                    if fired:
                        left = max(0, int(size) - fired)        # the shots just made came out of this magazine
                        fields["ammo"] = str(left)
                    SheetRestService(tx).add_weapon(actor, self.investigator_id, **fields)
                    if left is not None:
                        A.record_fired(tx, int(self.roll_id), int(size), left)  # type: ignore[arg-type]
                    text = render("b15w_added", self.lang, weapon=self.pick.name, hero=self.hero)
                    if family == C.THROWN and size and size > 1:
                        text += "\n" + render("fx18p_carried", self.lang)
                    if left is not None and fired > int(size):
                        text += "\n" + render("fx16a_added_more", self.lang, size=size, fired=fired)
                    elif left is not None:
                        key = "fx17b_added_uses" if family not in (C.FIREARM, C.BOW) else "b16c1_added_fired"
                        text += "\n" + render(key, self.lang, n=left, size=size, fired=fired)
                if left == 0 and family == C.FIREARM and self.roll_id is not None:
                    from cocbot.pulp import runs
                    run = runs.of_roll(tx, self.roll_id)
                    if run and run.end == runs.EMPTY and run.end_roll is not None:
                        from cocbot.combat_luck import set_of
                        end_set = set_of(tx, run.end_roll)
                        if (end_set[0].roll_id if end_set else run.end_roll) == self.roll_id:
                            text += "\n" + render("fx17b_added_empty", self.lang, id=run.end_roll)
        except CharacterError as e:
            self.used = False
            await interaction.response.send_message(f"⚠️ {localize(e.args[0] if e.args else str(e), self.lang)}",
                                                    ephemeral=True)
            return
        self.stop()
        await interaction.response.edit_message(content=text, view=None)

    async def _no(self, interaction) -> None:
        if self.used:
            await interaction.response.send_message(render("nb_used", self.lang), ephemeral=True)
            return
        self.used = True
        self.stop()
        await interaction.response.edit_message(content=render("b15w_not_added", self.lang, weapon=self.pick.name),
                                                view=None)


__all__ = ["AddView", "PickView", "PickedInteraction", "acting_for", "offer_add", "offer_add_for", "picking", "pinned"]
