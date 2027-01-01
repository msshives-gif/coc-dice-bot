"""Pick targets and hits, apply damage and reopen the Keeper's damage questions."""
from __future__ import annotations

import logging
from functools import partial
from typing import List, Optional, Sequence

import discord

from engine.discord import announcer, sheet_receipts, delivery, replies
from engine.table import audience, contracts
from apps.discord_bot.play.combat import damage_offers
from cocbot import damage_offers as rules
from apps.discord_bot.posts.questions import QuestionView, Receipt
from apps.discord_bot.posts.waiting import first_share
from apps.discord_bot.play.combat.combat_views import (
    DAMAGE_WINDOW, DamageView, applied_post, damage_message_id, damage_question,
)
from apps.discord_bot.play.combat.damage_text import target_hits, damage_text
from cocbot import combat as C
from cocbot.combat_apply import BLAST_RINGS, PendingHit, ZeroHits, apply_damage, menu_expect, remaining_shots
from cocbot.campaigns import journal, questions
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.storage.requests import current
from engine.storage.one_tx import one_tx
from engine.text import limits, refusals
from engine.text.i18n import Msg, label, render
from cocbot.rulesets import PULP
from cocbot.campaigns.service import CampaignService

log = logging.getLogger(__name__)


def finished_damage(db_path, user, channel, lang, *, roll=None, question=None):
    from cocbot.rolls import history
    d = history.finished_damage(db_path, user, channel, roll=roll, question=question)
    return Receipt(damage_text(d, lang, luck=False, db_path=db_path)) if d else None


def restore_damage(conn, db_path, q, lang):
    d = C.damage_by_id(conn, q["damage_id"])
    if not d or d.campaign_id != q["campaign_id"]:
        return None
    data, iid = q["snapshot"]["data"], q["investigator_id"]
    kind = q["kind"].split(".")[1]
    d, reverted = C.standing_damage(conn, d)
    if C.damage_complete(conn, d):
        return None
    parent = DamageView(db_path, d.id, lang, keeper=False)
    parent.reverted.update(reverted)
    parent.original_id = damage_message_id(conn, d.id, q["channel_id"])
    if kind in ("zero", "resist"):
        svc = CampaignService(conn)
        p = svc.participant(d.campaign_id, iid)
        if not p or p.status != "active":
            return None
        inv = svc._view(p)
        args = inv, d, data["chosen"], data["amounts"]
        pending = ZeroHits(*args, data["hits"], data["seen"]) if kind == "zero" else PendingHit(*args)
        pending.expect = data["expect"]
        return pending_choice(parent, lang, data["request"], pending, data["ring"])[0]
    if d.detail.get("luck_version") != data["version"] or d.hits != data["hits"]:
        return None
    people = data["people"]
    if d.detail.get("blast_yards"):
        people = [p for p in people if str(p[0]) not in d.detail.get("applied_hits", {})]
        if not people or kind == "ring" and not any(p[0] == iid for p in people):
            return None
    picker = ApplyPickView(parent, people, lang, data.get("offset", 0))
    if kind == "target":
        return picker
    if kind == "ring":
        return BlastPickView(picker, d, iid)
    if kind == "auto":
        groups = target_hits(d, remaining_shots(d))
        return AutoTargetPickView(picker, d, iid, groups) if groups else None
    if kind == "hits":
        left = [n for n in remaining_shots(d) if n in data["left"]]
        return HitPickView(parent, d, left, iid, lang, people) if left else None


def menu_data(d, people, **kwargs):
    return dict(people=people, hits=d.hits, version=d.detail.get("luck_version"), **kwargs)


def _armour_option(name: str, armour, lang: str, limit: int = 100) -> str:
    """The chooser's line for a participant with armour on the sheet, within an option's 100 characters: a long
    name is shortened, never the sentence (in both languages each keeps its own)."""
    return _armour_options([(name, armour)], lang, limit)[0]


def _armour_room(name: str, armour, lang: str, limit: int) -> int:
    # Not label(fit_field=): it falls back to English in both languages first, and this option keeps both sentences.
    short, room = name, len(name)
    while True:
        text = render("cb_apply_option_armour", lang, name=short, armour=armour)
        if len(text) <= limit or room <= 2:
            return room
        room = max(2, room - max(1, (len(text) - limit + 1) // (2 if lang == "both" else 1)))
        short = limits.fit(name, room, separators=())


def _armour_options(people, lang: str, limit: int = 100):
    """_armour_option for one menu's (name, armour) pairs: the names give way together, so that two different
    participants never read the same (engine/text/limits.py::apart)."""
    names = limits.apart([name for name, _ in people], [_armour_room(name, a, lang, limit) for name, a in people],
                         separators=())
    return [limits.fit(render("cb_apply_option_armour", lang, name=short, armour=a), limit, separators=())
            for short, (_, a) in zip(names, people)]


def _current(tx, picker, interaction):
    q = questions.get(tx, picker.question_id)
    if not q:
        raise InvalidState(Msg("action_gone"))
    if q["answer"] == "campaign.end":
        raise InvalidState(Msg("fxcc_ended"))
    if why := questions.refusal(tx, q, interaction.user.id, interaction.channel_id):
        raise InvalidState(refusals.message(why, audience.GM, private=True))
    d = rules.active(tx, picker.question_id)
    damage_offers.bind(tx, d.campaign_id, interaction.channel_id)
    return d


async def _replace(picker, interaction, content, view):
    async with delivery.card_edit(interaction, picker.parent.db_path, interaction.channel_id) as edit:
        await edit(content=limits.fit(content, limits.MESSAGE), view=view)


class ApplyPickView(QuestionView):
    """A Keeper picks the participant the damage goes to (private)."""

    def __init__(self, parent: DamageView, people, lang: str, offset: int = 0):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.used, self.people = parent, lang, False, list(people)
        with get_conn(parent.db_path) as conn:
            d = C.damage_by_id(conn, parent.damage_id)
            if d:
                d, _ = C.standing_damage(conn, d)
                self.remaining = C.remaining_blast(conn, d) if d.detail.get("blast_yards") else remaining_shots(d)
        self.expect = menu_expect(d) if d is not None else None
        attacker = d.investigator_id if d is not None else None
        others = [p for p in self.people if p[0] != attacker]
        own = [p for p in self.people if p[0] == attacker]
        size = limits.OPTIONS - len(own)
        if offset >= len(others):
            offset = 0
        listed = others[offset:offset + size] + own
        armoured = [(name, a) for _, name, a in listed if a]
        lines = iter(_armour_options(armoured, lang))
        opts = [discord.SelectOption(label=next(lines) if a else limits.fit(name, limits.OPTION_TEXT), value=str(iid),
                                     description=label("fx18t_attacker", lang, limits.OPTION_TEXT) if iid == attacker else None)
                for iid, name, a in listed]
        self.select = discord.ui.Select(placeholder=label("cb_apply_pick", lang, limits.PLACEHOLDER), options=opts, row=0)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        if len(others) > size:
            async def more(interaction):
                try:
                    with get_conn(parent.db_path) as conn, one_tx(conn) as tx:
                        _current(tx, self, interaction)
                        people = rules.targets(tx, d.id, interaction.user.id)
                    view = ApplyPickView(parent, people, lang, offset + size)
                except CharacterError as exc:
                    return await replies.reply_error(interaction, exc, parent.db_path)
                await _replace(self, interaction, render("cb_apply_pick", lang), view)
            button = discord.ui.Button(label=label("fx18t_more_targets", lang, 80), row=1)
            button.callback = more
            self.add_item(button)
        if d:
            damage_question(self, parent, d, "target", data=menu_data(d, self.people, offset=offset))

    async def _picked(self, interaction: discord.Interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if not values or values[0] not in {opt.value for opt in self.select.options}:
            return await replies.refuse(interaction, "gone", self.parent.db_path)
        receipt = None
        try:
            with get_conn(self.parent.db_path) as conn:
                d = _current(conn, self, interaction)
                if d.applied_to and not (d.detail.get("shots") or d.detail.get("auto")):
                    standing, _, done = rules.standing(conn, d)
                    if done:
                        receipt = damage_text(standing, self.lang, luck=False, db_path=self.parent.db_path)
                if not receipt:
                    # Reject a vanished target before asking which hits to apply.
                    contracts.sheet_revision(conn, int(values[0]))
            if receipt:
                return await replies.private(interaction, receipt, allowed_mentions=discord.AllowedMentions.none())
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, self.parent.db_path)
        if self.used:
            return await replies.refuse(interaction, "used", self.parent.db_path)
        if d is not None and d.detail.get("blast_yards"):
            iid = int(values[0])
            name = next((n for i, n, _ in self.people if i == iid), "?")
            self.stop()
            await _replace(self, interaction, render("fx18x_pick", self.lang, name=name), BlastPickView(self, d, iid))
            return
        if d is not None and d.detail.get("targets", 1) > 1:
            iid = int(values[0])
            if self.expect != menu_expect(d):
                await _menu_again(self, interaction, iid, render("fx15l_hits_changed", self.lang))
                return
            groups = target_hits(d, self.remaining)
            if not groups:
                await replies.reply_error(interaction, InvalidState(Msg("fx13c_hits_taken")), self.parent.db_path)
                return
            name = next((n for i, n, _ in self.people if i == iid), "?")
            await _replace(self, interaction, render("fx18a_pick", self.lang, name=name),
                           AutoTargetPickView(self, d, iid, groups))
            return
        left = self.remaining if d is not None and d.detail.get("shots") and not d.detail.get("barrels") else []
        if len(left) > 1:                                # several shots: which hits go to this participant
            name = next((n for i, n, _ in self.people if str(i) == str(values[0])), "?")
            if self.expect is not None and menu_expect(d) != self.expect:
                await _menu_again(self, interaction, int(values[0]), f"⚠️ {render('fx15l_hits_changed', self.lang)}")
                return
            await _replace(self, interaction, render("fx13c_pick_hits", self.lang, name=name),
                           HitPickView(self.parent, d, left, int(values[0]), self.lang, self.people))
            return
        await apply_and_post(self, interaction, int(values[0]), expect=self.expect)


def pending_choice(parent, lang, request, pending, ring):
    from apps.discord_bot.play.wounds.hit_resistance import HitChoice
    investigator_id = pending.inv.id
    shares = None
    def write(tx, inv, reduce, hit=pending):
        nonlocal shares
        shares = first_share(C.damage_by_id(tx, parent.damage_id))
        try:
            return apply_damage(tx, tx.presser, parent.damage_id, inv.id, hit.chosen, hit.expect,
                                resistance=True, reduce=reduce, amounts=hit.amounts, ring=ring)
        except InvalidState as exc:
            why = exc.args[0]
            if getattr(why, "code", None) in ("fx13y_hits_taken", "fx18x_already", "fx13y_barrels_one_target"):
                raise InvalidState(Msg("fx18f1_retry", why=why)) from exc
            if getattr(why, "code", None) == "fx15l_hits_changed":
                raise InvalidState(Msg("fx18f1_changed")) from exc
            raise

    async def post(it, result, note):
        text, view = applied_post(parent.db_path, result, lang, str(it.id))
        if len(result.rows) == 1:
            res = result.rows[0][4]
            if res and res.zero_hit and (res.receipt.ignored or res.ruleset != PULP and not res.states):
                note = ""  # already in the hit line
        if result.changed:
            old, new = result.changed
            note = "\n".join(filter(None, (render("fx18f1_amount", lang, old=old, new=new), note)))
        check = partial(damage_offers.check, parent.db_path, pending.cid, it.channel_id)
        status = await announcer.post(it, "\n".join(filter(None, (note, text))), view, check=check,
                                      standalone=True, gm_subject=shares)
        if status is delivery.Status.DELIVERED:
            await parent.refresh_distribution(it)

    if isinstance(pending, ZeroHits):
        from apps.discord_bot.play.wounds.zero_hit import ZeroChoice
        hits = [(render("fx18w_hit_id", lang, post=parent.damage_id, hit=n), loss)
                for n, loss in pending.hits]

        def apply(tx, hit=pending):
            nonlocal shares
            shares = first_share(C.damage_by_id(tx, parent.damage_id))
            return apply_damage(tx, tx.presser, parent.damage_id, investigator_id, hit.chosen, hit.expect,
                                amounts=hit.amounts, ring=ring)

        choice = ZeroChoice(parent.db_path, lang, pending.inv, pending.cid, request, hits, pending.seen,
                            apply, post)
        text = choice.prompt()
    else:
        choice = HitChoice(parent.db_path, lang, pending.inv, pending.cid, request, write, post)
        text = choice.prompt(" + ".join(map(str, pending.amounts)))
        if len(pending.amounts) > 1:
            text += "\n" + render("fx18p_many", lang)
    d = parent._damage()
    zero = isinstance(pending, ZeroHits)
    data = dict(chosen=pending.chosen, amounts=pending.amounts, expect=pending.expect, request=request, ring=ring,
                hits=getattr(pending, "hits", None), seen=getattr(pending, "seen", None))
    choice.validate_press = partial(validate_damage, campaign=pending.cid)
    if not zero:
        choice.answered_caption = f"**{pending.inv.name}** · {render('damage_applied', lang)}"
    choice.ask(parent.db_path, "damage.zero" if zero else "damage.resist", "keeper" if zero else "either",
               campaign=pending.cid, user=pending.inv.owner_user_id, investigator=investigator_id, damage=d.id,
               roll=d.roll_id, data=data, premises={"hp": 0} if zero else None,
               amounts={"hp": pending.inv.hp}, prompt=text)
    return choice, text


def validate_damage(tx, q, *, campaign):
    d = rules.active(tx, q["question_id"])
    if req := current.get():
        req.roll_id = d.roll_id
    damage_offers.bind(tx, campaign, q["channel_id"])


async def _dismiss(picker, interaction):
    async with delivery.card_edit(interaction, picker.parent.db_path, interaction.channel_id) as edit:
        await edit(content=render("action_saved", picker.lang), view=None)


async def apply_and_post(picker, interaction: discord.Interaction, investigator_id: int,
                         hit_numbers: Optional[Sequence[int]] = None, expect: Optional[dict] = None, *, ring=None) -> None:
    """The Keeper's Apply: the hits applied (all, or hit_numbers), the applied post, the damage post drawn again."""
    parent, lang = picker.parent, picker.lang
    picker.used = True
    actor = interaction.user.id
    d = parent._damage()
    if not d:
        return await replies.refuse(interaction, "gone", parent.db_path)
    check = partial(damage_offers.check, parent.db_path, d.campaign_id, interaction.channel_id)

    def write(conn):
        rules.active(conn, picker.question_id)
        damage_offers.bind(conn, d.campaign_id, interaction.channel_id)
        prefix = None
        try:
            terms = dict(expect, remaining=picker.remaining)
            return apply_damage(conn, actor, parent.damage_id, investigator_id, hit_numbers, terms,
                                offer=True, ring=ring), None
        except ZeroHits as zero:
            # The provisional claim rolled back. Write through the hit that reached zero now.
            first = zero.chosen.index(zero.hits[0][0])
            question = zero
            if first:
                from cocbot.campaigns.hits import zero_stamp
                prefix = apply_damage(conn, actor, parent.damage_id, investigator_id, zero.chosen[:first],
                                      zero.expect, split=True)
                live = CampaignService(conn).entry(actor, zero.cid, investigator_id).investigator
                question = ZeroHits(live, prefix.damage, zero.chosen[first:], zero.amounts[first:], zero.hits,
                                    zero_stamp(conn, zero.cid, investigator_id))
        except PendingHit as hit:
            question = hit
        return prefix, pending_choice(parent, lang, interaction.id, question, ring)

    try:
        outcome, pending = journal.perform(
            parent.db_path, interaction.id, actor, interaction.channel_id, d.campaign_id, "damage", write,
            hero=investigator_id, question=picker.question_id, selected=investigator_id,
            answer=(investigator_id, hit_numbers, ring))
    except CharacterError as e:
        picker.used = False
        if getattr(e.args[0] if e.args else None, "code", None) == "fx15l_hits_changed":
            await _menu_again(picker, interaction, investigator_id, replies.error_text(e, lang, parent.db_path))
            return
        await replies.reply_error(interaction, e, parent.db_path)
        return
    picker.stop()

    async def show():
        if req := current.get():
            req.roll_id = d.roll_id
        try:
            await _dismiss(picker, interaction)
        except (discord.HTTPException, OSError):
            if not outcome:
                raise
            # The write stands. Give the Keeper the result here, even for a roll owned by another player.
            receipt = sheet_receipts.Receipt()
            receipt.claim(private=True)
            text, _ = applied_post(parent.db_path, outcome, lang, str(interaction.id))
            await replies.private(interaction, receipt.with_text(text), allowed_mentions=discord.AllowedMentions.none())
            return delivery.Status.SAVED
        if outcome:
            text, view = applied_post(parent.db_path, outcome, lang, str(interaction.id))
            status = await announcer.post(interaction, text, view, check=check, standalone=True,
                                          gm_subject=first_share(d))
            if status is delivery.Status.DELIVERED:
                await parent.refresh_distribution(interaction)
        if pending:
            choice, prompt = pending
            await choice.present(interaction, prompt, followup=True, check=check,
                                 allowed_mentions=discord.AllowedMentions.none())

    await replies.committed(interaction, show(), number=d.roll_id, path=parent.db_path)


async def _menu_again(picker, interaction: discord.Interaction, investigator_id: int, refusal: str) -> None:
    """Luck changed the set after this menu was drawn: nothing was applied; the menu is drawn again
    from the post as it now stands, with the refusal above it."""
    parent, lang = picker.parent, picker.lang
    d = parent._damage()
    people = list(getattr(picker, "people", ()))
    left = remaining_shots(d) if d is not None and d.detail.get("shots") and not d.detail.get("barrels") else []
    picker.stop()
    if d is not None and len(left) > 1:
        name = next((n for i, n, _ in people if str(i) == str(investigator_id)), "?")
        content, view = f"{refusal}\n{render('fx13c_pick_hits', lang, name=name)}", \
            HitPickView(parent, d, left, investigator_id, lang, people)
    elif d is not None and people:
        content, view = f"{refusal}\n{render('cb_apply_pick', lang)}", ApplyPickView(parent, people, lang)
    else:
        content, view = refusal, None
    await _replace(picker, interaction, content, view)


class BlastPickView(QuestionView):
    """The hero is fixed here. Apply reads the post again and claims only this hero's share."""

    def __init__(self, picker, d, iid):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.people = picker.parent, picker.lang, picker.people
        self.remaining = picker.remaining
        self.used = False
        expect = menu_expect(d, [1])
        for divisor, key in BLAST_RINGS.items():
            title = label("fx18x_ring", self.lang, 80, share=Msg(key), amount=d.hits[0]["total"] // divisor)
            button = discord.ui.Button(label=title, style=discord.ButtonStyle.danger)

            async def pick(interaction, ring=divisor):
                if self.used:
                    await replies.refuse(interaction, "used", self.parent.db_path)
                    return
                await apply_and_post(self, interaction, iid, expect=expect, ring=ring)

            button.callback = pick
            self.add_item(button)
        damage_question(self, self.parent, d, "ring", iid=iid, data=menu_data(d, self.people))


class AutoTargetPickView(QuestionView):
    """Choose a whole target, even when only one target still has hits. The participant picker alone
    never accepts damage from a target the Keeper hasn't identified."""

    def __init__(self, picker: ApplyPickView, d: C.Damage, investigator_id: int, groups: dict):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.people = picker.parent, picker.lang, picker.people
        self.remaining = picker.remaining
        self.used, self.investigator_id = False, investigator_id
        self.groups, self.damage = groups, d
        hits = d.hits
        # Past Critical no more volleys can hit, so the targets with hits fit a single select.
        opts = [discord.SelectOption(value=str(target), label=label(
            "fx18a_choice", self.lang, 100, n=target, hits=len(numbers),
            total=sum(hits[n - 1]["total"] for n in numbers))) for target, numbers in groups.items()]
        self.select = discord.ui.Select(options=opts)
        self.select.callback = self._picked
        self.add_item(self.select)
        damage_question(self, self.parent, d, "auto", iid=investigator_id, data=menu_data(d, self.people, groups=groups))

    async def _picked(self, interaction: discord.Interaction) -> None:
        if self.used or not self.select.values:
            await replies.refuse(interaction, "used" if self.used else "gone", self.parent.db_path)
            return
        chosen = self.groups[int(self.select.values[0])]
        # apply_and_post reads this damage id again inside one_tx and checks every selected hit.
        await apply_and_post(self, interaction, self.investigator_id, chosen, menu_expect(self.damage, chosen))


class HitPickView(QuestionView):
    """Several shots, several hits: the Keeper picks which go to the participant chosen (private); the rest
    stay on the post for another Apply. Each choice names its hit (its shot and its damage), read
    again at the press."""

    def __init__(self, parent: DamageView, d: C.Damage, left: Sequence[int], investigator_id: int, lang: str,
                 people: Sequence = ()):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.used, self.investigator_id = parent, lang, False, investigator_id
        self.people, self.d = list(people), d
        self.remaining = list(left)
        opts = [discord.SelectOption(label=label("fx13c_hit_option", lang, 100, shot=d.hits[n - 1].get("shot", n),
                                                 total=d.hits[n - 1]["total"]), value=str(n), default=True)
                for n in left[:25]]
        self.select = discord.ui.Select(placeholder=label("fx13c_pick_hits_ph", lang, 150), options=opts, row=0,
                                        min_values=1, max_values=len(opts))
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        damage_question(self, parent, d, "hits", iid=investigator_id, data=menu_data(d, self.people, left=left))

    async def _picked(self, interaction: discord.Interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if not values or self.used:
            if self.used:
                await replies.refuse(interaction, "used", self.parent.db_path)
                return
            return await replies.refuse(interaction, "gone", self.parent.db_path)
        chosen = [int(v) for v in values]
        await apply_and_post(self, interaction, self.investigator_id, chosen, menu_expect(self.d, chosen))
