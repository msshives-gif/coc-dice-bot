"""The weapon pick before a weapon-skill roll (cocbot.combat_pick; docs/ROLLS.md "Combat").

Every start of a participant's or a personal investigator's weapon-skill roll (/check, an opposed roll's start and its
answer, several shots, automatic fire; a Keeper's request rolls with the pick made at /check) runs through picking():
when the roll's options name no weapon, the roller is first asked privately which weapon (the sheet's weapons for
the skill, unarmed for Brawl, "From the full list…" (the shared picker's search and pages over the list's weapons
for the skill, engine/discord/picker.py::listing), "No weapon" behind a warning), and the roll is made
and posted only once it is answered. Until answered, only the question is stored. After a roll made with
a list weapon that is not on the roller's sheet, the roller is asked once, privately, whether to add it.
"""
from __future__ import annotations

import dataclasses
import logging
from dataclasses import replace
from functools import partial
from types import SimpleNamespace
from typing import Awaitable, Callable, Optional

from engine.table import shown_ids
from engine.discord import announcer, sheet_receipts, attacks, contests, delivery, replies
import discord

from cocbot import combat_pick as P
from cocbot import weapon_list as WL, combat as C, combat_ammo as A
from cocbot.campaigns.modern import weapons_on
from engine.errors import CharacterError, InvalidState
from cocbot.rolls.check_run import CheckArgs, PickNeeded
from engine.storage.connection import busy, get_conn
from engine.text import limits, refusals
from engine.text.i18n import label, render, Msg
from cocbot.campaigns.checks import plan_check
from cocbot.characters.check_target import CheckTargetError
from cocbot.campaigns.service import CampaignService
from cocbot.characters.acting import chosen
from cocbot.db import repo_investigators
from cocbot.db.repo_skill_defs import skill_names_by_lang
from cocbot.rolls.service import RollService
from cocbot.characters.sheet_edit import SheetRestService
from engine.storage.one_tx import one_tx
from engine.storage import questions, requests
from engine.table import audience, contracts
from cocbot.ui import weapon_card

log = logging.getLogger(__name__)

PICK_WINDOW = 10 * 60           # the question stays open this long; unanswered, nothing is rolled

Go = Callable[[object, object], Awaitable[None]]


class _PickedResponse:
    """The pick's answer standing in for the command's own first response: its first message closes the private
    question and delivers the result to the audience chosen by the command."""

    def __init__(self, inner, lang: str, edit, path):
        self.edit, self.path = edit or inner.response.edit_message, path
        self._inner, self._lang, self._done = inner, lang, False
        req = requests.current.get()
        self.question = req.option_question if req and path else None

    def is_done(self) -> bool:
        return self._done

    async def send_message(self, content=None, **kw):
        self._done = True
        if self.question and kw.get("ephemeral"):
            # Only committed state tells us if even the last part of the writer succeeded.
            with get_conn(self.path) as tx:
                open_choice = questions.is_open(tx, self.question)
            if open_choice:
                return await replies.private(self._inner, content, **{k: v for k, v in kw.items() if k != "ephemeral"})
        await self.edit(content=render("b15w_rolled", self._lang), embed=None, view=None)
        kw = {k: v for k, v in kw.items() if not (k in ("view", "embed") and v is None)}
        if kw.get("ephemeral") or not self.path:
            return await self._inner.followup.send(content, wait=True, **kw)
        req = requests.current.get()
        check = partial(contests.check_destination, self.path, self._inner.channel_id)
        if not req or req.roll_id is None:
            check()  # a request before the roll still uses the interaction
            return await self._inner.followup.send(content, wait=True, **kw)
        try:
            return await announcer.announce(self._inner, req.channel, content, check=check,
                                            fallback_on_forbidden=True, wait=True, **kw)
        except sheet_receipts.DestinationChanged:
            # The committed roll's presenter has the right recovery hint for its audience.
            raise
        except Exception:
            await replies.delivery_problem(self._inner, req.roll_id, path=self.path, stage="luck_update")
            raise

    async def send_modal(self, modal):          # pragma: no cover - no roll path opens a form at its first answer
        raise RuntimeError("a form cannot follow the weapon pick")

    async def defer(self, *a, **k) -> None:
        self._done = True
        await self.edit(content=render("b15w_rolled", self._lang), view=None)


class PickedInteraction:
    """The command's interaction as the roll path sees it after the pick: the presser's user and the original
    command's id (the roll's request id), place and options; its first answer as _PickedResponse."""

    def __init__(self, inner, original, lang: str, *, edit=None, path=None):
        self._inner = inner
        self.response = _PickedResponse(inner, lang, edit, path)
        self.followup = inner.followup
        self.user = inner.user
        self.id = getattr(original, "id", None)
        self.guild_id = getattr(original, "guild_id", None)
        self.channel_id = getattr(original, "channel_id", None)
        self.locale = getattr(inner, "locale", None)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def pinned(db_path: str, roller: object, original, subject: str) -> tuple:
    """(campaign id or None, investigator id or None) the roller's roll of ``subject`` would be made
    for here now (the plan /check makes); (None, None) when it cannot be made."""
    try:
        with get_conn(db_path) as conn:
            plan = plan_check(conn, roller, getattr(original, "guild_id", None), getattr(original, "channel_id", None),
                              subject, pending=[])
    except Exception as exc:
        if busy(exc):
            raise
        return None, None
    return _pin_of(plan)


def _pin_of(plan) -> tuple:
    """(the campaign the roll is made in, by the roller's playing context: None for a personal roll; the
    investigator)."""
    ctx, inv = getattr(plan, "context", None), plan.target.investigator
    camp = getattr(ctx, "campaign", None) if ctx is not None else None
    return (None if camp is None else int(camp.id)), (None if inv is None else int(inv.id))


def latest_roll_id(db_path: str, user_id: object) -> int:
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT max(roll_id) FROM rolls WHERE user_id=?", (str(user_id),)).fetchone()
    return int(r[0] or 0)


async def picking(db_path: str, interaction, args, lang: str, go: Go, *, contest=None, opposed=None, party=None):
    """A prompt resumes the same command or contest answer. Party prompts retain their own question."""
    before = latest_roll_id(db_path, interaction.user.id)
    if opposed is not None:
        go = partial(go, opposed=opposed)
    try:
        await go(interaction, args)
    except PickNeeded as need:
        target = need.plan.target
        inv = target.investigator
        cid, iid = _pin_of(need.plan)
        data = dict(skill=target.key, title=target.label, hero=inv.name, variant=inv.ruleset,
                    roller=str(inv.owner_user_id), args=dataclasses.asdict(args), lang=lang, roll=contest,
                    opposed=opposed, request=getattr(interaction, "id", None))
        if party:
            parent, uid, post = party
            data["party_post"] = str(getattr(post, "id", None) or parent.post_key)
        host = Weapons(db_path, data, cid, iid, go)
        with get_conn(db_path) as tx:
            stage = host.stage(tx)
        prompt = attacks.Prompt.open(db_path, interaction, iid, cid, "option", data, stage, PICK_WINDOW)
        view = attacks.OptionView(interaction, prompt, host, lang, PICK_WINDOW)
        if party:
            parent.asking[uid] = view
        sent = None
        try:
            sent = await replies.private(interaction, view.text(), view=view)
        finally:
            if sent is None:
                view.stop()
                if party and parent.asking.get(uid) is view:
                    del parent.asking[uid]
                with get_conn(db_path) as db, one_tx(db) as tx:
                    questions.finish(tx, prompt.ask.key, "stale", str(interaction.user.id), "withdrawn")
        return view if sent is not None else None
    await offer_add(db_path, interaction, before, lang)
    return None


def restore(it, prompt):
    """Return the same option screen, with the continuation named by the stored terms."""
    from apps.discord_bot.play.rolls.contest import Contest, Response  # contest answers can themselves ask
    from apps.discord_bot.play.combat.ammo_views import ReloadView  # Reload shares acting_for
    q, data, path = prompt.ask, prompt.data, prompt.path
    if q.kind == "attack.action":
        return ReloadView.restored(prompt)
    if q.kind != "attack.option":
        return None
    if data["args"]["prompted"] and data["roller"] != q.user:
        from apps.discord_bot.play.rolls.followup_checks import roll_for  # party prompts can ask this question
        go = partial(roll_for, path=path, campaign=q.campaign, character=q.character, lang=data["lang"])
    elif number := data["roll"]:
        with get_conn(path) as tx:
            first = RollService(tx)._get(number)
            if not first or first.private or first.channel_id != str(it.channel_id):
                return None
        parent = Contest(path, first, first.investigator_name or "?", data["lang"], recovery=True)
        go = Response(parent, data["lang"])._answer
    else:
        from apps.discord_bot.play.rolls.check_command import proceed  # /check opens this option
        plain = it.client.tree.get_command("check").extras["plain_check"]
        go = partial(proceed, path, plain, opposed=data["opposed"])
    host = Weapons(path, data, q.campaign, q.character, go)
    return attacks.OptionView(it, prompt, host, data["lang"], PICK_WINDOW)


class Weapons:
    """The game's labels, row identity and continuation for a character option."""

    def __init__(self, path, data, campaign, character, go):
        self.db_path, self.data, self.go = path, data, go
        self.investigator_id, self.pin = character, (campaign, character)
        self.args = CheckArgs(**data["args"])
        self.lang, self.skill, self.ruleset = data["lang"], data["skill"], data["variant"]

    def stage(self, tx):
        choices = contracts.check_options(tx, self.investigator_id)
        picks = P.menu_picks(tx, self.investigator_id, self.skill, choices)
        return dict(mode="main", rows=[dataclasses.asdict(p) for p in picks])

    def validate(self, tx, it):
        from cocbot.rolls.opposed import invitation_refusal  # opposed checks also consume a weapon
        try:
            with chosen(self.data["roller"], self.investigator_id, resume=True):
                plan = plan_check(tx, self.data["roller"], it.guild_id, it.channel_id, self.args.target_or_skill,
                              hidden=self.args.hidden, pending=[])
        except (CharacterError, CheckTargetError):
            plan = None
        if not plan or _pin_of(plan) != self.pin:
            raise attacks.Withdrawn(Msg("b16c1_pick_gone", hero=self.data["hero"]))
        self.hero = plan.target.investigator.name
        if str(it.user.id) != self.data["roller"] and not audience.is_gm(tx, self.pin[0], it.user.id):
            raise InvalidState(refusals.message("gm_only"))
        if self.data["roll"]:
            first = RollService(tx)._get(self.data["roll"])
            if not first or first.private or first.channel_id != str(it.channel_id):
                raise InvalidState(Msg("po_not_found"))
            if why := invitation_refusal(tx, first, it.user.id):
                raise InvalidState(why)

    def menu(self, stage):
        lang, hero = self.lang, getattr(self, "hero", self.data["hero"])
        rows = [contracts.Entry(f"{P.SHEET_PREFIX}{w['weapon_id']}", w["name"], w["damage"] or "—")
                for w in stage["rows"]]
        if P.unarmed_allowed(self.skill):
            rows.append(contracts.Entry(P.UNARMED, render("b15w_opt_unarmed", lang), "1D3 + DB"))
        rows.extend((contracts.Entry(P.LIST, render("b15w_opt_list", lang), mark="📜"),
                     contracts.Entry(P.NONE, render("b15w_opt_none", lang), mark="🚫")))
        return attacks.Menu(render("b15w_ask", lang, hero=hero, skill=self.data["title"]),
                            render("b15w_pick_ph", lang), tuple(rows), P.LIST, P.NONE,
                            render("b15w_none_warn", lang, hero=hero), render("b15w_btn_none", lang),
                            render("b1_btn_back", lang))

    def listing(self, spot) -> contracts.Picks:
        """The list's weapons for the skill that this game offers (the modern-game switch), as picker entries. A
        search looks through the whole list: a weapon for another skill is listed with the skill it needs, and
        choosing it is refused in words naming that skill. The skill's own weapons come first."""
        with get_conn(self.db_path) as conn:
            modern = weapons_on(conn, self.pin[0], self.investigator_id)
            names = skill_names_by_lang(conn)
        own = P.list_for_skill(self.skill, self.ruleset)
        # The skill's own weapons first, then (searching) the others, each in the list's order.
        others = [w for w in WL.weapons() if w not in own] if spot.words else []
        found = WL.available(own + others, modern, self.ruleset)
        entries = tuple(e if P.list_skill(w, self.ruleset) == self.skill else replace(
                            e, disabled=render("b15w_needs_skill", self.lang, names, skill=P.list_skill(w, self.ruleset)))
                        for w, e in zip(found, weapon_card.entries(found, self.lang, self.ruleset)))
        # The note names the skill in the reader's language (the key, not the words the command was typed with).
        return contracts.Picks(entries, (), render("b15w_list_ph", self.lang),
                               render("b15w_list_note", self.lang, names, skill=self.skill,
                                      n=len(WL.available(own, modern, self.ruleset))),
                               **({"split": weapon_card.SPLIT}
                                  | weapon_card.unoffered(own + others, modern, self.ruleset, self.lang)))

    def select(self, tx, stage, key, listed):
        if listed:
            entry = WL.get(key)
            if not entry or not WL.offered(entry, weapons_on(tx, self.pin[0], self.investigator_id), self.ruleset):
                return None, render(refusals.key("changed"), self.lang)
            P.check_list_skill(entry, self.ruleset, self.skill)
            return P.from_list_or_sheet(tx, self.investigator_id, entry, self.ruleset, self.lang), None
        if key == P.NONE and stage["mode"] == "none":
            return P.Pick(P.NONE), None
        if key == P.UNARMED and P.unarmed_allowed(self.skill):
            return P.Pick(P.UNARMED, "", skill=self.skill, damage="1D3+DB"), None
        row = next((w for w in stage["rows"] if f"{P.SHEET_PREFIX}{w['weapon_id']}" == key), None)
        if not row:
            raise InvalidState(Msg("b1_weapon_gone"))
        pick = P.Pick(**row)
        if not P.same_weapon(pick, P.live_weapon(tx, self.investigator_id, pick)):
            return None, "⚠️ " + render("fx15w_weapon_changed", self.lang, weapon=pick.name)
        return pick, None

    async def selected(self, it, choice, edit, question):
        original = SimpleNamespace(id=self.data["request"], guild_id=it.guild_id, channel_id=it.channel_id)
        proxy = PickedInteraction(it, original, self.lang, edit=edit, path=self.db_path)
        with chosen(self.data["roller"], self.investigator_id, resume=True):
            await self.go(proxy, dataclasses.replace(self.args, pick=choice))
        if str(it.user.id) == self.data["roller"]:
            with get_conn(self.db_path) as tx:
                row = tx.execute("SELECT test_id FROM question_records WHERE question_id=?", (question,)).fetchone()
                roll = RollService(tx)._get(row[0]) if row and row[0] else None
            await offer_add_for(self.db_path, proxy, roll, self.lang)


def acting_for(conn, presser: object, investigator_id: int) -> object:
    """Whom a press that writes to this investigator's sheet acts as, read at the press: the presser
    when they own it; its owner when the presser is a Keeper (or assistant) of a campaign it is active in now. Anyone
    else is refused in words (InvalidState) and nothing is written."""
    inv = repo_investigators.get(conn, int(investigator_id))
    if inv is not None and str(inv.owner_user_id) == str(presser):
        return presser
    if inv is not None:
        rows = conn.execute("SELECT campaign_id FROM campaign_investigators WHERE investigator_id=? AND status='active' ORDER BY campaign_id",
                            (int(investigator_id),)).fetchall()
        for (cid,) in rows:
            try:
                CampaignService(conn).require_keeper(presser, int(cid))
                return inv.owner_user_id
            except CharacterError:
                continue
    raise InvalidState(Msg("b16c1_not_now", hero=inv.name if inv is not None else "?"))


# --- a list weapon not on the sheet ---------------------------------------------------------------------

async def offer_add(db_path: str, interaction, before: int, lang: str) -> None:
    """After the roll is posted: when the roller's first roll since ``before`` was made with a list weapon for an
    investigator of theirs that has no weapon of that name for that skill, the private question whether to add it
    (once per roll). Nothing otherwise."""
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
    """Question for one roll. With player and campaign_id, a Keeper's roll for that player's
    investigator: asked of the Keeper, whose Add writes to the player's sheet (the Keeper's role read again)."""
    owner = str(player) if player is not None else str(interaction.user.id)
    try:
        if roll is None or roll.investigator_id is None:
            return
        with get_conn(db_path) as conn:
            pick = P.of_roll(conn, roll.id)
            if pick is None or pick.source != P.LIST or WL.get(pick.list_id or "") is None:
                return
            inv = repo_investigators.get(conn, int(roll.investigator_id))
            from cocbot.combat_ammo import sheet_pick
            # Use the same name match as the weapon picker.
            if inv is None or str(inv.owner_user_id) != owner or P.on_sheet(conn, inv.id, pick) \
                    or sheet_pick(conn, inv.id, pick) is not None:
                return
    except Exception:                                   # noqa: BLE001 - the roll stands whatever happens here
        log.warning("Could not read a roll for the add-to-sheet question", exc_info=True)
        return
    campaign = campaign_id or roll.campaign_id
    try:
        with get_conn(db_path) as tx:
            sheet_receipts.guard_link(tx, interaction.channel_id, campaign=campaign, require_link=campaign is not None)
    except sheet_receipts.DestinationChanged:
        return  # The committed roll has its own delivery notice.
    # A personal investigator can roll in a campaign channel without occupying a seat.
    seat = campaign if roll.luck_scope == "campaign" else None
    view = AddView(db_path, interaction.user.id, inv.id, inv.name, pick, lang, player=player,
                   campaign_id=seat, roll_id=roll.id, channel=interaction.channel_id,
                   link=requests.current.get().guarded_link, hidden=roll.private)
    await replies.private(interaction, render("b15w_add_ask", lang, weapon=pick.name, hero=inv.name), view=view)


class AddView(announcer.View):
    """Add to the sheet (the weapons list's own writer: SheetRestService.add_weapon with weapon_list.sheet_fields)
    or Not now; answered once."""

    def __init__(self, db_path: str, user_id: object, investigator_id: int, hero: str, pick: P.Pick, lang: str, *,
                 player: object = None, campaign_id: Optional[int] = None, roll_id: Optional[int] = None,
                 channel: object = None, link=None, hidden=False):
        super().__init__(timeout=PICK_WINDOW)
        self.channel = channel                  # where the offer was made: pressed only there
        self.roll_id = roll_id                  # the attack the offer follows (its rounds fired)
        self.db_path, self.owner, self.investigator_id, self.hero, self.pick, self.lang = \
            db_path, str(user_id), investigator_id, hero, pick, lang
        self.player, self.campaign_id = player, campaign_id
        self.link, self.hidden = link, hidden
        self.used = False
        self.yes_button = discord.ui.Button(label=label("b15w_btn_add", lang, limits.BUTTON_LABEL), emoji="✅",
                                            style=discord.ButtonStyle.success)
        self.yes_button.callback = self._yes  # type: ignore[assignment]
        self.no_button = discord.ui.Button(label=label("b15w_btn_no_add", lang, limits.BUTTON_LABEL),
                                           style=discord.ButtonStyle.secondary)
        self.no_button.callback = self._no  # type: ignore[assignment]
        self.yes_button.custom_id = f"weapon:add:{roll_id}:{self.owner}"
        self.no_button.custom_id = f"weapon:skip:{roll_id}:{self.owner}"
        self.add_item(self.yes_button)
        self.add_item(self.no_button)

    async def interaction_check(self, interaction) -> bool:
        return await replies.admit(interaction, audience.ACTOR, audience.About(channel=self.channel, actor=self.owner),
                                   self.db_path, channel=self.channel is not None)

    async def _yes(self, interaction) -> None:
        if self.used:
            await replies.refuse(interaction, "used", self.db_path)
            return
        self.used = True
        entry = WL.get(self.pick.list_id or "")
        try:
            with get_conn(self.db_path) as conn, one_tx(conn) as tx:     # read and write as one
                sheet_receipts.guard_link(tx, interaction.channel_id)
                if (requests.current.get().guarded_link != self.link
                        or A.reload_seat(tx, self.player or self.owner, interaction.channel_id,
                                         self.investigator_id) != self.campaign_id
                        or self.player and not audience.is_gm(tx, self.campaign_id, interaction.user.id)):
                    raise InvalidState(Msg("b16c1_not_now", hero=self.hero))
                if self.hidden:
                    requests.typed(None, quiet=True)
                    sheet_receipts.private_only()
                actor = acting_for(tx, interaction.user.id, self.investigator_id)   # who may act, read at the press
                inv = repo_investigators.get(tx, self.investigator_id)
                roll = RollService(tx)._get(self.roll_id) if self.roll_id is not None else None
                cid = roll.campaign_id if roll and roll.investigator_id == self.investigator_id else None
                WL.require(entry, weapons_on(tx, cid, self.investigator_id), getattr(inv, "ruleset", None))
                fields = WL.sheet_fields(entry, getattr(inv, "ruleset", None), self.lang)
                # Numeric ammo counts down even above the Reload column's limit (Minigun).
                size = fields.get("ammo_capacity") or C.plain_ammo(fields.get("ammo"))
                family = C.family(tx, self.pick.skill)
                left = None
                fired = 0
                there = A.sheet_pick(tx, self.investigator_id, self.pick)       # read the sheet again
                # A sheet count entered since the roll can exist even when the list gives no capacity.
                got = A.counted(tx, self.investigator_id, there)
                new_count = there is None and size is not None and A.keeps_count(family, size, self.pick.skill)
                if self.roll_id is not None and (got or new_count) and not A.round_counted(tx, int(self.roll_id)):
                    fired = A.rounds_fired(tx, int(self.roll_id))   # counted at the press
                if there is not None:
                    live = got[0] if got is not None else P.live_weapon(tx, self.investigator_id, there)
                    if got is not None and fired and got[1] > 0:
                        before, left = A.take_fired(tx, int(self.roll_id), live, fired)  # type: ignore[arg-type]
                        text = render("fx16a_add_there", self.lang, weapon=live.name, hero=self.hero)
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
                    text = render("kp_applied", self.lang)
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
                            text += "\n" + render("fx17b_added_empty", self.lang,
                                                id=shown_ids.shown(tx, run.end_roll))
        except CharacterError as e:
            self.used = False
            await replies.reply_error(interaction, e, self.db_path)
            return
        self.stop()
        if self.hidden:
            text = sheet_receipts.Receipt().with_text(text)
        async with delivery.card_edit(interaction, self.db_path, self.channel):
            await replies.edit_private(interaction, text, fallback=True)
        if not self.hidden:
            await announcer.deliver(self.db_path, it=interaction)

    async def _no(self, interaction) -> None:
        if self.used:
            await replies.refuse(interaction, "used", self.db_path)
            return
        self.used = True
        self.stop()
        async with delivery.card_edit(interaction, self.db_path, self.channel):
            await replies.edit_private(interaction, render("b15w_not_added", self.lang, weapon=self.pick.name),
                                       fallback=True)


__all__ = ["AddView", "PickedInteraction", "acting_for", "offer_add", "offer_add_for", "picking",
           "pinned", "latest_roll_id"]
