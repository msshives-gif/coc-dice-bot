"""Choose the patient and ask the Keeper to rule on a potentially fatal First Aid or Medicine roll."""
from __future__ import annotations

from dataclasses import asdict
from typing import Optional

import discord

from apps.discord_bot.play.rolls.roll_actions import _redraw_roll
from apps.discord_bot.play.wounds.heal_views import HEAL_SKILLS, heal_roll
from apps.discord_bot.play.wounds.pulp_next import dying_view
from apps.discord_bot.posts import announcer
from apps.discord_bot.posts.once_views import _say, ctx_for, post_followup
from apps.discord_bot.posts.panels import Ctx, reply_error, PANEL_TIMEOUT, OwnedView
from apps.discord_bot.posts.post_views import drop_buttons
from apps.discord_bot.posts.questions import Question, QuestionView

from cocbot.campaigns import event_kinds as ek
from cocbot.campaigns.event_kinds import FIRST_AID_FATAL as FATAL_EVENT
from cocbot.campaigns.questions import finish
from cocbot.campaigns.service import CampaignService, KEEPER_ROLES
from cocbot.campaigns.standing import refusal, pulp_changed, require_pulp
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, render
from cocbot.pulp.one_tx import one_tx
from cocbot.pulp.states import DEAD, DYING, STABILISED, held, fatal_ruling
from cocbot.rolls.combined import as_skill
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import state_lines


def first_aid_roll(roll):
    """The roll as the fatal choice reads it: First Aid's own fumble first, else First Aid and the verdict
    agreeing (cocbot.rolls.combined.as_skill)."""
    fumbled = as_skill(roll, ("first_aid",), fumble=True)
    if fumbled is not None and outcome(fumbled).fumble:
        return fumbled
    return as_skill(roll, ("first_aid",))


def fatal_kind(conn, roll) -> Optional[str]:
    """Keep Pulp First Aid's own fumble rule. Otherwise only a failed push qualifies."""
    if (roll is None or roll.campaign_id is None or roll.luck_scope != "campaign" or roll.replaced_by is not None):
        return None
    aid = first_aid_roll(roll) if roll.rules.ruleset == PULP else None
    if aid is not None and outcome(aid).fumble:
        return "fumble"
    if roll.attempt != "pushed":
        return None
    skill = heal_roll(roll)
    if skill is None or outcome(skill).passed:
        return None
    return "push" if aid is not None else skill.subject_key


def _fatal_result(conn, roll):
    kinds = (FATAL_EVENT, ek.FIRST_AID_DIED, ek.FIRST_AID_SPARED)
    marks = ",".join("?" for _ in kinds)
    return conn.execute(f"SELECT kind, new_value FROM campaign_events WHERE kind IN ({marks}) AND ref_id=? "
                        "AND reverted_by_event_id IS NULL", (*kinds, roll.id)).fetchone()


def _fatal_patients(conn, roll):
    """One specific wound mark per patient. Standard First Aid leaves a temporary HP until Medicine."""
    svc = CampaignService(conn)
    cid = roll.campaign_id
    here = svc.campaign_for_channel(roll.channel_id)
    if (not here or here.id != cid or refusal(conn, cid, roll.investigator_id)
            or svc.channel_rules(cid)[1].ruleset != roll.rules.ruleset):
        return {}
    people = {}
    for p in svc.active_participants(cid):
        marks = held(conn, cid, p.investigator_id)
        if DEAD in marks:
            continue
        if DYING in marks and p.hp == 0:
            mark = marks[DYING]
        elif roll.rules.ruleset != PULP and STABILISED in marks and p.hp == 1:
            mark = marks[STABILISED]
        else:
            continue
        people[p.investigator_id] = (svc._view(p).name, mark)
    return people


def offer_fatal(conn, roll) -> bool:
    return bool(fatal_kind(conn, roll) and not _fatal_result(conn, roll) and _fatal_patients(conn, roll))


def fatal_lines(conn, roll, lang: str):
    kind = fatal_kind(conn, roll)
    if kind is None:
        return []
    result = _fatal_result(conn, roll)
    if result:
        code = f"sw_w_fa_fatal_done_{kind}" if result[0] == FATAL_EVENT else result[0]
        return [render(code, lang, name=result[1])]
    if not _fatal_patients(conn, roll):
        return []
    if kind in HEAL_SKILLS:
        return [render("fx17c2_medical_offer", lang)]
    lines = [render(f"sw_w_fa_fatal_{kind}", lang)]
    if roll.attempt == "pushed":
        lines.append(render("fx17c2_pulp_healer", lang))
    return lines


async def press_fatal(parent, interaction: discord.Interaction, lang: str) -> None:
    """The healer may name a pushed roll's patient. Only a Keeper can decide the outcome."""
    user = interaction.user.id
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
        kind = fatal_kind(conn, roll)
        changed = kind and roll.rules.ruleset == PULP and pulp_changed(conn, roll.campaign_id)
        keeper = roll is not None and CampaignService(conn).role_of(roll.campaign_id, user) in KEEPER_ROLES
        healer = roll is not None and roll.attempt == "pushed" and str(user) == str(roll.user_id)
        people = _fatal_patients(conn, roll) if kind and not _fatal_result(conn, roll) else {}
    if not keeper and not healer:
        await _say(interaction, f"⚠️ {render('nt_keeper_only', lang)}")
        return
    if changed:
        await _say(interaction, render("fx17c_talent_rules", lang))
        return
    if not people:
        await _say(interaction, f"⚠️ {render('sw_w_fa_fatal_none', lang)}")
        return
    direct = keeper and kind in ("fumble", "push")   # existing Pulp First Aid picker
    view = FatalPickView(parent, roll, people, lang, user, getattr(interaction, "message", None), kind, direct)
    await interaction.response.send_message(render("sw_w_fa_fatal_pick" if direct else "fx17c2_medical_pick", lang),
                                            ephemeral=True, view=view)


def _withdraw_fatal(conn, roll_id, actor, iid):
    """Replace the previous nomination under the same lock as its successor."""
    previous = conn.execute("SELECT question_id, investigator_id FROM questions "
                            "WHERE roll_id=? AND kind='fatal.rule' AND status='open'", (roll_id,)).fetchall()
    for key, _ in previous:
        finish(conn, key, "withdrawn", actor, iid)
    return any(patient != iid for _, patient in previous)


class FatalPickView(Question, OwnedView):
    def __init__(self, parent, roll, people, lang, user, roll_message, kind, direct, reopened=False):
        super().__init__(Ctx(db_path=parent.db_path, owner_id=int(user), guild_id=roll.guild_id, lang=lang,
                             channel_id=roll.channel_id))
        self.parent, self.roll_id, self.campaign_id, self.lang = parent, roll.id, roll.campaign_id, lang
        self.roll_message, self.used = roll_message, False
        self.kind, self.direct, self.people = kind, direct, people
        self.reopened = reopened
        options = [discord.SelectOption(label=name[:100], value=str(iid))
                   for iid, (name, _) in list(people.items())[:25]]
        self.select = discord.ui.Select(placeholder=label("sw_w_fa_fatal_pick_short", lang, 100), options=options)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        self.details = dict(people={i: [n, asdict(m)] for i, (n, m) in people.items()},
                            kind=kind, direct=direct, reopened=reopened, user=user)
        if not reopened:
            self.ask(parent.db_path, "fatal.pick", "opener", user=user, campaign=roll.campaign_id,
                     roll=roll.id, data=self.details)

    def _current(self, conn, iid):
        roll = RollService(conn)._get(self.roll_id)
        if (fatal_kind(conn, roll) != self.kind or roll.campaign_id != self.campaign_id
                or _fatal_result(conn, roll)):
            raise InvalidState(Msg("sw_w_fa_fatal_none"))
        if roll.rules.ruleset == PULP:
            require_pulp(conn, roll.campaign_id)
        patient = _fatal_patients(conn, roll).get(iid)
        if not patient or patient != self.people.get(iid):
            raise InvalidState(Msg("fx17c2_patient_changed"))
        return roll, patient

    async def _picked(self, interaction: discord.Interaction) -> None:
        if self.used or not self.select.values or int(interaction.user.id) != self.ctx.owner_id:
            return
        self.used = True
        iid = int(self.select.values[0])
        self.stop()
        if self.direct:
            await self.settle(interaction, iid, True)
            return
        try:
            with self.answering(interaction, iid) as conn:
                roll, (name, _) = self._current(conn, iid)
                if str(roll.user_id) != str(interaction.user.id):
                    CampaignService(conn).require_keeper(interaction.user.id, self.campaign_id)
                changed = _withdraw_fatal(conn, self.roll_id, interaction.user.id, iid)
                choice = FatalChoiceView(self, iid, tx=conn)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await interaction.response.edit_message(content=render("pp_posted", self.lang), view=None)
        code = "fx17c2_medical_choice" if self.kind in HEAL_SKILLS else "fx17c2_pulp_choice"
        text = render(code, self.lang, name=name, id=self.roll_id)
        if changed:
            text = render("fxcb_patient_changed", self.lang, name=name) + "\n" + text
        await post_followup(interaction, text, choice)

    async def settle(self, interaction, iid, dies, question=None):
        actor, cid = interaction.user.id, self.campaign_id
        try:
            with (question or self).answering(interaction, (iid, dies)) as conn:
                svc = CampaignService(conn)
                svc.require_keeper(actor, cid)
                roll, (name, mark) = self._current(conn, iid)
                changed = self.direct and _withdraw_fatal(conn, self.roll_id, actor, iid)
                changes = ()
                event = ek.FIRST_AID_SPARED
                if dies:
                    event = FATAL_EVENT if self.kind in ("push", "fumble") else ek.FIRST_AID_DIED
                ruling = svc._log(cid, actor, event, iid, roll.subject_key, None, name, ref_id=self.roll_id)
                if dies:
                    changes = fatal_ruling(svc, cid, iid, actor, ruling, mark)
        except CharacterError as e:
            await reply_error(interaction, e, ctx_for(self.parent.db_path, interaction, self.lang))
            return False
        code = f"sw_w_fa_fatal_applied_{self.kind}" if event == FATAL_EVENT else event
        text = render(code, self.lang, name=name) + state_lines(changes, self.lang)
        if changed:
            text = render("fxcb_patient_changed", self.lang, name=name) + "\n" + text
        view = dying_view(self.parent.db_path, changes, self.lang, f"fatal:{self.roll_id}")
        if self.reopened:
            await interaction.response.send_message(text, view=view, allowed_mentions=discord.AllowedMentions.none())
        elif self.direct:
            await interaction.response.edit_message(content=render("pp_posted", self.lang), view=None)
            await post_followup(interaction, text, view)
        else:
            receipt = announcer.Receipt(message=getattr(interaction, "message", None))
            await interaction.response.edit_message(content=receipt.with_text(text), view=view, allowed_mentions=discord.AllowedMentions.none())
            receipt.claim()
        await _redraw_roll(self.parent, self.roll_message)
        return True


def reopened_choice(ctx, roll_id, iid):
    """The original post may be gone. Give the restored patient's Keeper a fresh decision."""
    with get_conn(ctx.db_path) as db, one_tx(db) as conn:
        roll = RollService(conn)._get(roll_id)
        kind = fatal_kind(conn, roll)
        people = _fatal_patients(conn, roll) if kind and not _fatal_result(conn, roll) else {}
        if iid not in people:
            return None
        _withdraw_fatal(conn, roll_id, ctx.owner_id, iid)
        pick = FatalPickView(ctx, roll, {iid: people[iid]}, ctx.lang, ctx.owner_id, None, kind, False, reopened=True)
        return FatalChoiceView(pick, iid, tx=conn)


class FatalChoiceView(QuestionView):
    def __init__(self, pick, iid, *, tx=None):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.message = None
        self.pick, self.iid = pick, iid
        name = pick.people[iid][0]
        self.die = discord.ui.Button(label=label("fxcb_die", pick.lang, 80, name=name), style=discord.ButtonStyle.danger)
        self.other = discord.ui.Button(label=label("fxcb_other", pick.lang, 80, name=name))
        self.die.callback = self._answer(True)
        self.other.callback = self._answer(False)
        self.add_item(self.die)
        self.add_item(self.other)
        self.ask(pick.parent.db_path, "fatal.rule", "keeper", campaign=pick.campaign_id,
                 investigator=iid, roll=pick.roll_id, data=pick.details, tx=tx)

    async def on_timeout(self) -> None:
        await drop_buttons(self)

    def _answer(self, dies):
        async def press(interaction):
            if await self.pick.settle(interaction, self.iid, dies, self):
                self.stop()
        return press
