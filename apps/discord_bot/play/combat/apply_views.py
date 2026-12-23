"""Pick targets and hits, apply damage and reopen the Keeper's damage questions."""
from __future__ import annotations

import logging
from typing import List, Optional, Sequence

import discord

from engine.discord import announcer, replies
from apps.discord_bot.posts.questions import QuestionView, Receipt
from apps.discord_bot.play.combat.combat_views import (
    DAMAGE_WINDOW, ArmourModal, DamageView, applied_post, damage_message_id, damage_question,
)
from apps.discord_bot.play.combat.damage_text import target_hits, damage_text
from cocbot import combat as C
from cocbot.combat_apply import BLAST_RINGS, PendingHit, ZeroHits, apply_damage, menu_expect
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text import limits
from engine.text.i18n import Msg, label, render
from cocbot.rulesets import PULP
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns import questions

log = logging.getLogger(__name__)


def _shared_damage(d):
    return d.detail.get("blast_yards") or d.detail.get("shots") or d.detail.get("targets", 1) > 1


def finished_damage(db_path, user, channel, lang, *, roll=None, question=None):
    """A Keeper can still see the final distribution when no picker remains."""
    with get_conn(db_path) as conn:
        if question is None:
            row = conn.execute("SELECT question_id FROM questions WHERE roll_id=? AND channel_id=? "
                               "AND kind='damage.post' ORDER BY question_id DESC LIMIT 1",
                               (roll, str(channel))).fetchone()
            question = questions.get(conn, row[0]) if row else None
        if not question or not questions.allowed(conn, question, user, channel):
            return None
        try:
            questions.check_subject(conn, question)
        except CharacterError:
            return None
        d = C.damage_by_id(conn, question["damage_id"])
        if not d or d.campaign_id != question["campaign_id"] or not _shared_damage(d):
            return None
        d, _ = C.standing_damage(conn, d)
        if C.damage_complete(conn, d):
            return Receipt(damage_text(d, lang, luck=False, db_path=db_path))
    return None


def restore_damage(conn, db_path, q, lang):
    d = C.damage_by_id(conn, q["damage_id"])
    if not d or d.campaign_id != q["campaign_id"]:
        return None
    data, iid = q["snapshot"]["data"], q["investigator_id"]
    kind = q["kind"].split(".")[1]
    d, reverted = C.standing_damage(conn, d)
    if C.damage_complete(conn, d):
        return None
    parent = DamageView(db_path, d.id, lang, recovery=True)
    parent.reverted.update(reverted)
    parent.original_id = damage_message_id(conn, d.id, q["channel_id"])
    if kind == "post":
        return parent
    if kind == "armour":
        return ArmourModal(parent, lang, data["armour"])
    if kind in ("zero", "resist"):
        svc = CampaignService(conn)
        p = svc._participant(d.campaign_id, iid)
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
        groups = target_hits(d, _hits_left(d))
        return AutoTargetPickView(picker, d, iid, groups) if groups else None
    if kind == "hits":
        left = [n for n in _hits_left(d) if n in data["left"]]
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


class ApplyPickView(QuestionView):
    """A Keeper picks the participant the damage goes to (private)."""

    def __init__(self, parent: DamageView, people, lang: str, offset: int = 0):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.used, self.people = parent, lang, False, list(people)
        d = parent._damage()                            # the set as this menu was opened on
        self.expect = menu_expect(d) if d is not None else None
        attacker = d.investigator_id if d is not None else None
        others = [p for p in self.people if p[0] != attacker]
        own = [p for p in self.people if p[0] == attacker]
        size = 25 - len(own)
        if offset >= len(others):
            offset = 0
        listed = others[offset:offset + size] + own
        armoured = [(name, a) for _, name, a in listed if a]
        lines = iter(_armour_options(armoured, lang))
        opts = [discord.SelectOption(label=next(lines) if a else name[:100], value=str(iid),
                                     description=label("fx18t_attacker", lang, 100) if iid == attacker else None)
                for iid, name, a in listed]
        self.select = discord.ui.Select(placeholder=label("cb_apply_pick", lang, 150), options=opts, row=0)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        if len(others) > size:
            async def more(interaction):
                await parent._apply(interaction, offset + size)
            button = discord.ui.Button(label=label("fx18t_more_targets", lang, 80), row=1)
            button.callback = more
            self.add_item(button)
        if d:
            damage_question(self, parent, d, "target", data=menu_data(d, self.people, offset=offset))

    async def _picked(self, interaction: discord.Interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if not values or self.used:
            if self.used:
                await replies.refuse(interaction, "used", self.parent.db_path)
                return
            return await replies.refuse(interaction, "gone", self.parent.db_path)
        d = self.parent._damage()
        if d is not None and d.detail.get("blast_yards"):
            iid = int(values[0])
            name = next((n for i, n, _ in self.people if i == iid), "?")
            self.stop()
            await interaction.response.edit_message(content=render("fx18x_pick", self.lang, name=name),
                                                    view=BlastPickView(self, d, iid))
            return
        if d is not None and d.detail.get("targets", 1) > 1:
            iid = int(values[0])
            if self.expect != menu_expect(d):
                await _menu_again(self, interaction, iid, render("fx15l_hits_changed", self.lang))
                return
            groups = target_hits(d, _hits_left(d))
            if not groups:
                await replies.reply_error(interaction, InvalidState(Msg("fx13c_hits_taken")), self.parent.db_path)
                return
            name = next((n for i, n, _ in self.people if i == iid), "?")
            await interaction.response.edit_message(content=render("fx18a_pick", self.lang, name=name),
                                                    view=AutoTargetPickView(self, d, iid, groups))
            return
        left = _hits_left(d) if d is not None and d.detail.get("shots") and not d.detail.get("barrels") else []
        if len(left) > 1:                                # several shots: which hits go to this participant
            name = next((n for i, n, _ in self.people if str(i) == str(values[0])), "?")
            if self.expect is not None and menu_expect(d) != self.expect:
                await _menu_again(self, interaction, int(values[0]), f"⚠️ {render('fx15l_hits_changed', self.lang)}")
                return
            await interaction.response.edit_message(content=render("fx13c_pick_hits", self.lang, name=name),
                                                    view=HitPickView(self.parent, d, left, int(values[0]), self.lang,
                                                                     self.people))
            return
        await apply_and_post(self, interaction, int(values[0]), expect=self.expect)


def _hits_left(d: C.Damage) -> List[int]:
    applied = d.detail.get("applied_hits") or {}
    return [] if d.applied_to is not None else [n for n in range(1, len(d.hits) + 1) if str(n) not in applied]


def pending_choice(parent, lang, request, pending, ring):
    from apps.discord_bot.play.wounds.hit_resistance import HitChoice
    investigator_id = pending.inv.id
    def write(tx, inv, reduce, hit=pending):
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
        await announcer.post(it, "\n".join(filter(None, (note, text))), view)
        await parent.refresh_distribution(it)

    if isinstance(pending, ZeroHits):
        from apps.discord_bot.play.wounds.zero_hit import ZeroChoice
        hits = [(render("fx18w_hit_id", lang, post=parent.damage_id, hit=n), loss)
                for n, loss in pending.hits]

        def apply(tx, hit=pending):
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
    choice.ask(parent.db_path, "damage.zero" if zero else "damage.resist", "keeper" if zero else "either",
               campaign=pending.cid, user=pending.inv.owner_user_id, investigator=investigator_id, damage=d.id,
               roll=d.roll_id, data=data, premises={"hp": 0} if zero else None,
               amounts={"hp": pending.inv.hp}, prompt=text)
    return choice, text


async def apply_and_post(picker, interaction: discord.Interaction, investigator_id: int,
                         hit_numbers: Optional[Sequence[int]] = None, expect: Optional[dict] = None, *, ring=None) -> None:
    """The Keeper's Apply: the hits applied (all, or hit_numbers), the applied post, the damage post drawn again."""
    parent, lang = picker.parent, picker.lang
    picker.used = True
    actor = interaction.user.id
    prefix = question = None
    try:
        with picker.answering(interaction, (investigator_id, hit_numbers, ring), selected=investigator_id) as conn:
            try:
                outcome = apply_damage(conn, actor, parent.damage_id, investigator_id, hit_numbers, expect,
                                       offer=True, ring=ring)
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
            if question:
                from engine.storage.connection import using_connection
                with using_connection(parent.db_path, conn):
                    choice, text = pending_choice(parent, lang, interaction.id, question, ring)
        if question:
            raise question
    except PendingHit as pending:
        picker.stop()
        await interaction.response.edit_message(content=render("pp_posted", lang), view=None)
        if prefix:
            text_so_far, view = applied_post(parent.db_path, prefix, lang, str(interaction.id))
            await announcer.post(interaction, text_so_far, view)
            await parent.refresh_distribution(interaction)
        await choice.present(interaction, text, followup=True, allowed_mentions=discord.AllowedMentions.none())
        return
    except CharacterError as e:
        picker.used = False
        if getattr(e.args[0] if e.args else None, "code", None) == "fx15l_hits_changed":
            await _menu_again(picker, interaction, investigator_id, replies.error_text(e, lang, parent.db_path))
            return
        await replies.reply_error(interaction, e, parent.db_path)
        return
    picker.stop()
    text, view = applied_post(parent.db_path, outcome, lang, str(interaction.id))
    await interaction.response.edit_message(content=render("pp_posted", lang), view=None)
    try:
        await announcer.post(interaction, text, view)
    except discord.HTTPException:
        log.warning("Could not post applied damage %s", parent.damage_id)
        await replies.private(interaction, f"{render('pp_post_failed', lang)}\n{text}")
    # Apply stays on the post once every hit is applied: a hit whose hit-point line the History
    # reverts can be applied again from it (a press while nothing is free is refused in words)
    await parent.refresh_distribution(interaction)


async def _menu_again(picker, interaction: discord.Interaction, investigator_id: int, refusal: str) -> None:
    """Luck changed the set after this menu was drawn: nothing was applied; the menu is drawn again
    from the post as it now stands, with the refusal above it."""
    parent, lang = picker.parent, picker.lang
    d = parent._damage()
    people = list(getattr(picker, "people", ()))
    left = _hits_left(d) if d is not None and d.detail.get("shots") and not d.detail.get("barrels") else []
    picker.stop()
    if d is not None and len(left) > 1:
        name = next((n for i, n, _ in people if str(i) == str(investigator_id)), "?")
        content, view = f"{refusal}\n{render('fx13c_pick_hits', lang, name=name)}", \
            HitPickView(parent, d, left, investigator_id, lang, people)
    elif d is not None and people:
        content, view = f"{refusal}\n{render('cb_apply_pick', lang)}", ApplyPickView(parent, people, lang)
    else:
        content, view = refusal, None
    await interaction.response.edit_message(content=content[:2000], view=view)


class BlastPickView(QuestionView):
    """The hero is fixed here. Apply reads the post again and claims only this hero's share."""

    def __init__(self, picker, d, iid):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.people = picker.parent, picker.lang, picker.people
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
