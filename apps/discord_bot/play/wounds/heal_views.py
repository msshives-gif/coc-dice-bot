"""Offer healing after a successful First Aid or Medicine roll and apply it to the chosen patient."""
from __future__ import annotations

import logging

import discord

from apps.discord_bot.play.rolls.roll_actions import pulp_action_recorded, hero_owns_roll, redraw_roll, hero_refusal
from apps.discord_bot.play.wounds.wound_followups import SanityRollView, dying_view
from apps.discord_bot.play.wounds.wake_views import wake_view
from apps.discord_bot.posts import announcer, replies
from apps.discord_bot.posts.panels import Ctx, OwnedView
from apps.discord_bot.posts.post_views import join_views
from apps.discord_bot.posts.questions import Question

from cocbot.campaigns import wounds
from cocbot.campaigns.carried import in_force
from cocbot.campaigns.event_kinds import PULP_HEAL as HEAL_EVENT
from cocbot.campaigns.quick_adjust import quick_adjust
from cocbot.campaigns.service import CampaignService, resource_max, resource_value, CampaignService as _CS
from cocbot.characters.service import CharacterError, InvalidState, NotFound
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.pulp import rules as R
from cocbot.pulp.judged import medicine_point, first_aid_before
from cocbot.pulp.one_tx import one_tx
from cocbot.pulp.service import PulpService
from cocbot.pulp.states import (
    DEAD,
    DYING,
    STABILISED,
    held,
    UNCONSCIOUS_CON,
    UNCONSCIOUS_ZERO,
    held_keys,
    names_text,
    MAJOR_WOUND,
    dying_removed,
)
from cocbot.pulp.states_std import healing
from cocbot.rolls.combined import as_skill
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import heal_text
from cocbot.ui.quick_adjust_text import result_text

log = logging.getLogger(__name__)


HEAL_SKILLS = ("first_aid", "medicine")


def heal_key(roll_id: int) -> str:
    return f"nb_heal:{roll_id}"


def heal_done(conn, roll_id: int) -> bool:
    return pulp_action_recorded(conn, heal_key(roll_id)) or conn.execute(
        "SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (HEAL_EVENT, int(roll_id))).fetchone() is not None


def _std_campaign_roll(roll) -> bool:
    """A standard 7e participant's own roll in its campaign (the Heal button's 7e case)."""
    return (roll.rules.ruleset != PULP and roll.luck_scope == "campaign" and roll.investigator_id is not None
            and roll.campaign_id is not None and roll.replaced_by is None and roll.opposed_of is None)


def heal_roll(roll):
    """The roll as its healing reads it: its First Aid or Medicine, in either position of a combined roll,
    at the lower of that skill's level and the verdict's (cocbot.rolls.combined.as_skill); None: none to heal with."""
    return as_skill(roll, HEAL_SKILLS)


def offer_heal(conn, roll) -> bool:
    roll = heal_roll(roll)
    if roll is None or not ((hero_owns_roll(conn, roll) or _std_campaign_roll(roll)) and roll.subject_kind == "skill"
            and roll.subject_key in HEAL_SKILLS and outcome(roll).passed and not heal_done(conn, roll.id)):
        return False
    return roll.luck_scope != "campaign" or bool(heal_candidates(conn, roll))


def heal_candidates(conn, roll):
    """In a campaign: the investigators the roll's healing can go to: the roller's own and every other active
    participant, those below their HP maximum only, the roller's own first."""
    svc = CampaignService(conn)
    rows = conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND status='active' "
                        "ORDER BY utc_epoch(joined_at) NULLS LAST", (int(roll.campaign_id),)).fetchall()
    out = []
    for (iid,) in rows:
        inv = svc._view(svc._participant(roll.campaign_id, iid))
        hp, top = resource_value(inv, "hp"), resource_max(inv, "hp")
        if hp is not None and top is not None and hp < top:
            out.append(inv)
    out = [i for i in out if DEAD not in held(conn, roll.campaign_id, i.id)]     # Dead heals nothing
    # the dying first (and the stabilised)
    dying = {i.id for i in out if {DYING, STABILISED} & set(held(conn, roll.campaign_id, i.id))}
    out.sort(key=lambda i: (i.id not in dying, i.id != roll.investigator_id))
    return out


def self_heal_refusal(conn, roll, target_id: int):
    """Why the roller's own investigator is not this roll's patient: marked Unconscious or Dying in the
    campaign (another participant may still heal them). None: they may be. Outside a campaign the marks
    it carries are the ones in force (carried.in_force), and a Keeper lifts them in a campaign."""
    if roll.investigator_id is None or int(target_id) != int(roll.investigator_id):
        return None
    marked = {DYING, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO}
    if roll.campaign_id is None:
        camp, marks = in_force(conn, int(target_id))
        if camp is not None or not marked & {m.state_key for m in marks}:
            return None
        return Msg("fx14m_heal_self_carried", name=roll.investigator_name or "?")
    if not marked & set(held(conn, roll.campaign_id, int(target_id))):
        return None
    return Msg("b14s_heal_self_marked", name=roll.investigator_name or "?")


def dying_ids(conn, campaign_id, people) -> set:
    """Which of ``people`` the bot holds as dying in the campaign."""
    return {i.id for i in people if DYING in held(conn, campaign_id, i.id)}


async def press_heal(parent, interaction: discord.Interaction, lang: str) -> None:
    """The roller's investigator is healed as /pulp heal heals for this roll's skill, Extreme from the roll; in a
    campaign posted in the channel (and in its history), otherwise shown to the roller. Once per roll."""
    from apps.discord_bot.play.luck.pulp_views import rng
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
    why = hero_refusal(parent.db_path, interaction, roll)
    if why is not None:
        await replies.private(interaction, f"⚠️ {render(why, lang)}")
        return
    roll = heal_roll(roll)                      # the healing skill's own result and level
    if roll is None or not outcome(roll).passed:
        await replies.private(interaction, f"⚠️ {render('b16s_not_success', lang)}")
        return
    extreme = outcome(roll).extreme
    if roll.luck_scope == "campaign":           # in a campaign: whom to heal (the roller's own or another participant)
        with get_conn(parent.db_path) as conn:
            done = heal_done(conn, roll.id)
            people = [] if done else heal_candidates(conn, roll)
            own = None if done or roll.investigator_id is None else self_heal_refusal(conn, roll, roll.investigator_id)
        if own is not None:                     # not the roller's own patient while marked
            people = [i for i in people if i.id != roll.investigator_id]
        if done:
            await replies.private(interaction, f"⚠️ {render('nb_heal_done', lang)}")
            return
        if not people and own is not None:
            await replies.private(interaction, f"⚠️ {localize(own, lang)}")
            return
        if not people:
            await replies.private(interaction, f"⚠️ {render('nb_heal_nobody', lang)}")
            return
        pick = "tr2_aid_pick" if roll.subject_key == "first_aid" else "nb_heal_pick"
        await replies.private(interaction, render(pick, lang),
                              view=HealPickView(parent, roll, people, lang,
                                                                  getattr(interaction, "message", None)))
        return
    if roll.investigator_id is not None:        # outside a campaign, the carried marks hold
        with get_conn(parent.db_path) as conn:
            own = self_heal_refusal(conn, roll, roll.investigator_id)
        if own is not None:
            await replies.private(interaction, f"⚠️ {localize(own, lang)}")
            return
    try:
        with parent.heal_button.question.answering(interaction, "heal") as conn:
            current = heal_roll(RollService(conn)._get(roll.id))
            if (not current or current.state_version != roll.state_version or not outcome(current).passed
                    or hero_refusal(parent.db_path, interaction, current)):
                raise InvalidState(Msg("roll_changed"))
            res = PulpService(conn).heal(interaction.user.id, roll.subject_key, rng(), extreme=extreme,
                                         guild_id=interaction.guild_id,
                                         channel_id=getattr(interaction, "channel_id", None),
                                         request_id=heal_key(roll.id))
    except CharacterError as e:
        await replies.reply_error(interaction, e, parent.db_path)
        return
    text = heal_text(res, lang)
    from apps.discord_bot.play.rolls.improvement_views import heal_tick_hint
    text += heal_tick_hint(parent.db_path, roll.id, lang)
    if res.replayed:
        await replies.private(interaction, f"{render('pp_replayed', lang)}\n{text}")
        return
    from apps.discord_bot.play.luck.pulp_cog import send_result
    await send_result(interaction, text, public=res.campaign_id is not None)
    await redraw_roll(parent, getattr(interaction, "message", None))


def heal_other(conn, user_id: object, channel_id: object, roll_id: int, target_id: int, rng):
    """The roll's healing given to one active participant of its campaign (the roller's own investigator or another),
    through the campaign's writer with the roller as actor: a history line for the HP and one that keys the healing to
    the roll, so a roll heals once. Returns (QuickResult, dice)."""
    with one_tx(conn) as tx:
        return _heal_other(tx, user_id, channel_id, roll_id, target_id, rng)


def _heal_other(conn, user_id, channel_id, roll_id, target_id, rng):
    roll = RollService(conn)._get(int(roll_id))
    if roll is None or roll.luck_scope != "campaign" or str(roll.user_id) != str(user_id):
        raise NotFound(Msg("roll_not_found"))
    roll = heal_roll(roll)                      # the healing skill's own result and level
    if roll is None:
        raise InvalidState(Msg("b16s_not_success"))
    extreme = outcome(roll).extreme
    # the 7e amounts and states (cocbot.campaigns.wounds), by the campaign's ruleset now, whatever it was when
    # the skill was rolled
    std = CampaignService(conn).channel_rules(roll.campaign_id)[1].ruleset != PULP
    # (Pulp Cthulhu p. 67, Keeper Rulebook p. 65): in Pulp, a Medicine success for a hero who had
    # Medicine's follow-up since their last hit is that day's +1 to natural healing, not another 1D4.
    # One count with `/pulp heal medicine` (cocbot.pulp.judged.medicine_point): once a game day, reverted heals not
    # counted; refused in words otherwise
    day_point = None
    pulp_med = not std and roll.subject_key == "medicine"
    if pulp_med:
        p0 = _CS(conn)._participant(roll.campaign_id, int(target_id))
        who = _CS(conn)._view(p0).name if p0 is not None else "?"
        first = medicine_point(conn, roll.campaign_id, int(target_id), who)
        day_point = None if first is None else first.source
    if day_point is None:
        wounds.treatment_day(conn, roll.campaign_id, target_id, roll.subject_key, roll=roll)
    h = (wounds.std_healing(roll.subject_key, rng) if std else R.Healing("medicine", (), 1) if day_point is not None
         else R.healing(roll.subject_key, rng, extreme=extreme))

    def resolve(svc):
        if heal_done(svc.conn, roll.id):
            raise InvalidState(Msg("nb_heal_done"))
        now = heal_roll(RollService(svc.conn)._get(roll.id))      # read again under the write lock
        if now is None or not outcome(now).passed:
            raise InvalidState(Msg("b16s_not_success"))
        ctx = svc.context(user_id, channel_id)
        if ctx is None or ctx.campaign.id != roll.campaign_id or ctx.investigator.id != roll.investigator_id:
            raise InvalidState(Msg("nb_other_hero"))
        p = svc._participant(roll.campaign_id, int(target_id))
        if p is None or p.status != "active":
            raise NotFound(Msg("not_in_campaign"))
        view = svc._view(p)
        if (svc.channel_rules(roll.campaign_id)[1].ruleset != PULP) != std:     # changed in between: press again
            raise InvalidState(Msg("s3_ruleset_moved"))
        from cocbot.pulp.states import DEAD, DYING, held
        # Check the patient's state before treatment (pp. 66-67).
        marks = held(svc.conn, roll.campaign_id, view.id)
        if DEAD in marks:
            raise InvalidState(Msg("sw_w_heal_dead", name=view.name))
        own = self_heal_refusal(svc.conn, roll, view.id)        # read again under the write lock
        if own is not None:
            raise InvalidState(own)
        if not std and roll.subject_key == "medicine" and DYING in marks:
            raise InvalidState(Msg("sw_w_heal_dying_medicine", name=view.name))
        if pulp_med:                                    # read again under the write lock
            if (medicine_point(svc.conn, roll.campaign_id, view.id, view.name) is None) != (day_point is None):
                raise InvalidState(Msg("fxcls_med_changed", name=view.name))
        if std:
            wounds.refuse_heal(svc.conn, roll.campaign_id, view, roll.subject_key)
        return ctx.campaign, view

    def after(svc, camp, inv, changes) -> None:
        svc._log(camp.id, user_id, HEAL_EVENT, inv.id, "heal", "medicine_point" if day_point else None,
                 roll.subject_label, ref_id=roll.id)

    with healing(roll.subject_key if std else None):
        res = quick_adjust(conn, user_id, resolve, {"hp": f"+{h.amount}"}, reason=roll.subject_label, after=after)
    return res, h.dice, day_point


class HealPickView(Question, OwnedView):
    """In a campaign: the roller picks whom the roll heals; the healing is posted in the channel."""

    def __init__(self, parent, roll, people, lang: str, roll_message=None):
        super().__init__(Ctx(db_path=parent.db_path, owner_id=int(roll.user_id), guild_id=roll.guild_id, lang=lang,
                             channel_id=roll.channel_id))
        self.parent, self.roll_id, self.lang, self.roll_message = parent, roll.id, lang, roll_message
        self.healer, self.skill = roll.investigator_name or "?", roll.subject_label
        self.parent_skill = roll.subject_key            # first_aid / medicine
        self.used = False
        with get_conn(parent.db_path) as conn:
            dying = dying_ids(conn, roll.campaign_id, people)
        with get_conn(parent.db_path) as conn:
            stab = {i.id for i in people if STABILISED in held(conn, roll.campaign_id, i.id)}
        options = [discord.SelectOption(label=render("s1_heal_option" if i.id in dying else
                                                     "s3_heal_option_stab" if i.id in stab else "nb_heal_option", lang,
                                                     name=i.name, hp=resource_value(i, "hp"),
                                                     max=resource_max(i, "hp"))[:100], value=str(i.id))
                   for i in people[:25]]
        self.select = discord.ui.Select(placeholder=label("nb_heal_pick_short", lang, 100), options=options)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        self.people = {i.id: i.hp for i in people[:25]}
        self.ask(parent.db_path, "heal", "opener", campaign=roll.campaign_id, roll=roll.id,
                 user=roll.user_id, data=self.people)

    async def _picked(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.luck.pulp_views import rng
        if self.used:
            await replies.private(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return
        values = getattr(self.select, "values", None) or []
        if not values:
            return
        std_med = False                                 # a 7e Medicine is asked as First Aid is
        if self.parent_skill == "medicine":
            with get_conn(self.parent.db_path) as conn:
                roll = RollService(conn)._get(self.roll_id)
                std_med = roll is not None and CampaignService(conn).channel_rules(roll.campaign_id)[1].ruleset != PULP
        if self.parent_skill == "first_aid" or std_med:     # the same injuries again: warned, not refused
            with get_conn(self.parent.db_path) as conn:
                roll = RollService(conn)._get(self.roll_id)
                before = (first_aid_before(conn, roll.campaign_id, int(values[0]), self.parent_skill)
                          if roll is not None else None)
                name = next((o.label for o in self.select.options if o.value == values[0]), "?")
                p = CampaignService(conn)._participant(roll.campaign_id, int(values[0])) if roll else None
                if p is not None:
                    name = CampaignService(conn)._view(p).name
            if before is not None:
                self.used = True
                await interaction.response.edit_message(
                    content=render("cs_s_medicine_again" if std_med else "sw_w_first_aid_again", self.lang, name=name,
                                   id=before[0], healer=before[1]),
                    view=HealAgainView(self, int(values[0])))
                return
        self.used = True
        await self._give(interaction, int(values[0]))

    async def _give(self, interaction: discord.Interaction, target_id: int, question=None) -> None:
        from apps.discord_bot.play.luck.pulp_views import rng
        try:
            with (question or self).answering(interaction, target_id) as conn:
                res, dice, day_point = heal_other(conn, interaction.user.id, getattr(interaction, "channel_id", None),
                                       self.roll_id, target_id, rng())
        except CharacterError as e:
            self.used = False
            await replies.reply_error(interaction, e, self.parent.db_path)
            return
        self.stop()
        how = " + ".join(str(d) for d in dice) if dice else render("sw_w_how_max", self.lang)    # no "()"
        if day_point is not None:               # the day's Medicine point (Pulp Cthulhu p. 67)
            how = render("cs_s_how_day_point", self.lang)
        std = res.ruleset != PULP               # the 7e amounts, the rules said, the stabilised's button
        if std:
            from apps.discord_bot.play.wounds.wound_views import heal_how
            how = heal_how(dice, self.lang)
        note = ("fx17c_emergency" if self.parent_skill == "first_aid" and dying_removed(res.states)
                else f"s3_note_{self.parent_skill}")
        text = "\n".join([render("nb_healed", self.lang, healer=self.healer, skill=self.skill,
                                 name=res.investigator.name, how=how)]
                         + [render("s1_stabilised", self.lang, name=c.name) for c in dying_removed(res.states)]
                         + [result_text(res, self.lang)]
                         + ([render(note, self.lang)] if std else [])
                         + ([render("fxcls_med_point_note", self.lang, name=res.investigator.name,
                                    source=day_point)] if day_point is not None else []))
        from apps.discord_bot.play.rolls.improvement_views import heal_tick_hint
        text += heal_tick_hint(self.parent.db_path, self.roll_id, self.lang)
        view = dying_view(self.parent.db_path, res.states, self.lang, f"heal:{self.roll_id}") if std else None
        if std:
            with get_conn(self.parent.db_path) as conn:
                keys = held_keys(conn, res.campaign.id, target_id)
            remaining = [k for k in keys if k in (UNCONSCIOUS_ZERO, MAJOR_WOUND)]
            if remaining:
                text += "\n" + render("tr2_still", self.lang, name=res.investigator.name,
                                      marks={c: names_text(remaining, c) for c in ("en", "zh")})
        saved = [] if std else dying_removed(res.states)
        if saved:               # (pp. 66-67): back from the edge of death, a Sanity roll (0/1) follows
            c = saved[0]
            text += "\n" + render("sw_w_saved_san", self.lang, name=c.name)
            if c.user_id:
                view = SanityRollView(Ctx(db_path=self.parent.db_path, owner_id=int(c.user_id), guild_id=None,
                                          lang=self.lang), (c.investigator_id, c.name))
        wake = wake_view(self.parent.db_path, res.campaign.id, res.investigator.id, res.investigator.name, self.lang)
        if wake is not None:    # (K pp. 65, 69): the mark a failed CON roll set stays; the Keeper's press
            text += "\n" + render("b16s_heal_unconscious", self.lang, name=res.investigator.name)
            view = wake if view is None else join_views(view, wake)
        await interaction.response.edit_message(content=render("pp_posted", self.lang), view=None)
        try:
            extra = {"view": view} if view is not None else {}
            await announcer.post(interaction, text, view)
        except discord.HTTPException:
            log.warning("Could not post the healing of roll %s", self.roll_id)
            await replies.private(interaction, f"{render('pp_post_failed', self.lang)}\n{text}")
        await redraw_roll(self.parent, self.roll_message)


class HealAgainView(Question, OwnedView):
    """A second First Aid on the same injuries: "Heal anyway" or Cancel, for the roller."""

    def __init__(self, pick: "HealPickView", target_id: int):
        super().__init__(pick.ctx)
        self.pick, self.target_id = pick, target_id
        self.go = discord.ui.Button(label=label("sw_w_btn_heal_anyway", pick.lang, 80), emoji="🩹",
                                    style=discord.ButtonStyle.primary)
        self.go.callback = self._go  # type: ignore[assignment]
        self.cancel = discord.ui.Button(label=label("kp_btn_cancel", pick.lang, 80))
        self.cancel.callback = self._cancel  # type: ignore[assignment]
        self.add_item(self.go)
        self.add_item(self.cancel)
        self.ask(pick.ctx.db_path, "heal.again", "opener", roll=pick.roll_id, user=pick.ctx.owner_id,
                 investigator=target_id, data=pick.people)

    async def _go(self, interaction: discord.Interaction) -> None:
        self.stop()
        await self.pick._give(interaction, self.target_id, self)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        try:
            with self.answering(interaction, "cancel", withdrawn=True):
                pass
        except CharacterError as exc:
            await replies.reply_error(interaction, exc, self.ctx.db_path)
            return
        self.stop()
        self.pick.used = False
        await interaction.response.edit_message(content=render("kp_cancelled", self.pick.lang), view=None)
