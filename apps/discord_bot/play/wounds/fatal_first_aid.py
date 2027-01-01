"""Choose the patient and ask the Keeper to rule on a potentially fatal First Aid or Medicine roll."""
from __future__ import annotations

from dataclasses import asdict

import discord

from apps.discord_bot.play.rolls.roll_actions import redraw_roll
from apps.discord_bot.play.wounds.wound_followups import dying_view
from engine.discord import replies
from apps.discord_bot.play.once_views import post_followup
from apps.discord_bot.posts.panels import Ctx, PANEL_TIMEOUT, OwnedView
from engine.discord.post_views import drop_buttons
from apps.discord_bot.posts.questions import Question, QuestionView

from cocbot import event_kinds as ek
from cocbot.event_kinds import FIRST_AID_FATAL as FATAL_EVENT
from cocbot.campaigns.fatal_treatment import (
    fatal_due, fatal_kind, fatal_patients, fatal_result, first_aid_roll, offer_fatal,
)
from cocbot.campaigns.questions import finish
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.standing import pulp_changed, require_pulp
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, render
from engine.storage.one_tx import one_tx
from cocbot.pulp.roll_actions import HEAL_SKILLS
from cocbot.pulp.states import fatal_ruling
from cocbot.rolls.service import RollService
from cocbot.rulesets import PULP
from cocbot.ui.wound_text import state_lines
from engine.table import audience


def fatal_lines(conn, roll, lang: str):
    kind = fatal_kind(roll)
    if kind is None:
        return []
    result = fatal_result(conn, roll)
    if result:
        code = f"sw_w_fa_fatal_done_{kind}" if result[0] == FATAL_EVENT else result[0]
        return [render(code, lang, name=result[1])]
    if not fatal_patients(conn, roll):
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
        kind = fatal_kind(roll)
        changed = kind and roll.rules.ruleset == PULP and pulp_changed(conn, roll.campaign_id)
        keeper = roll is not None and audience.is_gm(conn, roll.campaign_id, user)
        # The healer of a pushed roll may name its patient; otherwise only a Keeper.
        rule = audience.ACTOR_OR_GM if roll is not None and roll.attempt == "pushed" else audience.GM
        why = audience.refusal(conn, rule, audience.About(campaign=getattr(roll, "campaign_id", None),
                                                          actor=getattr(roll, "user_id", None)), user)
        people = fatal_patients(conn, roll) if kind and not fatal_result(conn, roll) else {}
    if why is not None:
        await replies.refuse(interaction, why, parent.db_path, audience=rule)
        return
    if changed:
        await replies.private(interaction, render("fx17c_talent_rules", lang))
        return
    if not people:
        await replies.private(interaction, f"⚠️ {render('sw_w_fa_fatal_none', lang)}")
        return
    direct = keeper and kind in ("fumble", "push")   # existing Pulp First Aid picker
    view = FatalPickView(parent, roll, people, lang, user, getattr(interaction, "message", None), kind, direct)
    await replies.private(interaction, render("sw_w_fa_fatal_pick" if direct else "fx17c2_medical_pick", lang), view=view)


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

    def _current(self, conn, iid, *, ruling=False):
        roll = RollService(conn)._get(self.roll_id)
        if (fatal_kind(roll) != self.kind or roll.campaign_id != self.campaign_id
                or fatal_result(conn, roll)):
            raise InvalidState(Msg("sw_w_fa_fatal_none"))
        if roll.rules.ruleset == PULP:
            require_pulp(conn, roll.campaign_id)
        patient = fatal_patients(conn, roll, ruling=ruling).get(iid)
        if not patient or patient != self.people.get(iid):
            raise InvalidState(Msg("fx17c2_patient_changed"))
        return roll, patient

    async def _picked(self, interaction: discord.Interaction) -> None:
        if not await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.ctx.owner_id),
                                   self.ctx.db_path):
            return None
        if self.used or not self.select.values:
            return await replies.refuse(interaction, "used" if self.used else "gone", self.ctx.db_path)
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
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await interaction.response.edit_message(content=render("pp_posted", self.lang), view=None)
        code = "fx17c2_medical_choice" if self.kind in HEAL_SKILLS else "fx17c2_pulp_choice"
        text = render(code, self.lang, name=name, id=roll.shown)
        if changed:
            text = render("fxcb_patient_changed", self.lang, name=name) + "\n" + text
        await post_followup(interaction, text, choice)

    async def settle(self, interaction, iid, dies, question=None):
        actor, cid = interaction.user.id, self.campaign_id
        try:
            with (question or self).answering(interaction, (iid, dies)) as conn:
                svc = CampaignService(conn)
                svc.require_keeper(actor, cid)
                roll, (name, mark) = self._current(conn, iid, ruling=question is not None)
                changed = self.direct and _withdraw_fatal(conn, self.roll_id, actor, iid)
                changes = ()
                event = ek.FIRST_AID_SPARED
                if dies:
                    event = FATAL_EVENT if self.kind in ("push", "fumble") else ek.FIRST_AID_DIED
                ruling = svc.log_event(cid, actor, event, iid, roll.subject_key, None, name, ref_id=self.roll_id)
                if dies:
                    changes = fatal_ruling(svc, cid, iid, actor, ruling, mark)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.parent.db_path)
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
            # An edit cannot alert the patient. Leave the change for the same fresh receipt as a reopened ruling.
            await interaction.response.edit_message(content=text, view=view, allowed_mentions=discord.AllowedMentions.none())
        await redraw_roll(self.parent, self.roll_message, interaction, ruled_push=roll if roll.attempt == "pushed" else None)
        return True


def reopened_choice(ctx, roll_id, iid):
    """The original post may be gone. Give the restored patient's Keeper a fresh decision."""
    with get_conn(ctx.db_path) as db, one_tx(db) as conn:
        due = fatal_due(conn, roll_id, iid)
        if not due:
            return None
        roll, kind, patient = due
        _withdraw_fatal(conn, roll_id, ctx.owner_id, iid)
        pick = FatalPickView(ctx, roll, {iid: patient}, ctx.lang, ctx.owner_id, None, kind, False, reopened=True)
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
