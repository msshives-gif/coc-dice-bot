"""The next step the rules attach to a result, offered on the result as a button that works once.

* A fumbled melee or firearms check of a Pulp hero: "Ignore the fumble", the /pulp shrug_fumble action keyed to the roll
  (request id ``nb_fumble:<roll>``), after which the roll's message says it was ignored.
* A successful First Aid or Medicine check of a Pulp hero: "Heal", the /pulp heal healing for that kind with Extreme
  taken from the roll (request id ``nb_heal:<roll>``), for the roller's own investigator. A standard 7e
  participant's success in its campaign offers it too, with the 7e amounts (First Aid 1, Medicine 1D3) and states.
* An applied /pulp wound that calls for a CON roll: "Roll CON" (an ordinary check) and "Stay conscious (Luck)".
* Avoiding Certain Death: "Roll Sanity" (an ordinary check; in a campaign the Keeper's "Sanity loss" button follows).
* a psychic-skill check of a hero with Psychic Power: "Pay the cost" (cocbot.pulp.psychic), the power's magic
  points rolled and taken once, posted with MP old -> new; a cost that varies asks for the amount in a one-line form.

Presentation only: every rule and number comes from PulpService and the roll services. Rules: docs/PULP.md.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional
from weakref import WeakValueDictionary

from apps.discord_bot import announcer
import discord

from apps.discord_bot.questions import Question, QuestionView, QuestionModal

from apps.discord_bot.views import Ctx, OwnedView, reply_error
from cocbot.rolls.outcome import outcome
from cocbot.characters.check_target import CheckTargetError
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP

log = logging.getLogger(__name__)

HEAL_SKILLS = ("first_aid", "medicine")


def fumble_key(roll_id: int) -> str:
    return f"nb_fumble:{roll_id}"


def heal_key(roll_id: int) -> str:
    return f"nb_heal:{roll_id}"


def _done(conn, key: str) -> bool:
    return conn.execute("SELECT 1 FROM pulp_events WHERE request_id=?", (key,)).fetchone() is not None


def fumble_chain_key(conn, roll_id: int) -> str:
    """The fumble key of the first roll of the roll's chain of after-roll talent replacements: ignoring the fumble is
    charged once per chain (a talent applied after the fumble was ignored keeps it ignored)."""
    from cocbot.pulp.roll_talents import replaces
    rid, seen = int(roll_id), {int(roll_id)}
    while True:
        prev = replaces(conn, rid)
        if prev is None or prev in seen:
            return fumble_key(rid)
        seen.add(prev)
        rid = prev


HEAL_EVENT = "pulp_heal"        # the campaign event that says a roll's healing was given (ref_id: the roll)


def heal_done(conn, roll_id: int) -> bool:
    return _done(conn, heal_key(roll_id)) or conn.execute(
        "SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (HEAL_EVENT, int(roll_id))).fetchone() is not None


def _melee_or_firearm(conn, roll) -> bool:
    """A Fighting or Firearms skill (their categories); Dodge is neither."""
    if roll.subject_kind != "skill" or not roll.subject_key:
        return False
    r = conn.execute("SELECT category_key FROM skill_defs WHERE key=?", (roll.subject_key,)).fetchone()
    return r is not None and r[0] in ("combat", "shooting")


def _ours(conn, roll, sides: bool = False) -> bool:
    """A Pulp hero's own roll whose Luck is the hero's (not a Keeper's or an outsider's roll in a campaign channel, nor
    a campaign participant's roll outside the campaign's channels, where its numbers cannot change). ``sides``:
    a side of an opposed roll counts too."""
    from cocbot.characters.service import playing_campaign
    return (roll.rules.ruleset == PULP and roll.investigator_id is not None and roll.luck_scope != "none"
            and roll.replaced_by is None and (sides or roll.opposed_of is None)
            and not (roll.luck_scope == "personal" and playing_campaign(conn, roll.investigator_id)))


def fumble_cost(roll) -> int:
    """What ignoring this roll's fumble costs where it was rolled (0: not allowed), as the action decides it."""
    return int(roll.rules.pulp_fumble_cost or 0) if roll.luck_scope == "campaign" else R.FUMBLE_COST


def offer_fumble(conn, roll) -> bool:
    """Ignore a weapon fumble or malfunction on a single roll, opposed side or member of a set."""
    return (_ours(conn, roll, sides=True) and fumble_cost(roll) > 0 and _melee_or_firearm(conn, roll)
            and (outcome(roll).fumble or outcome(roll).malfunction is not None)
            and not _done(conn, fumble_chain_key(conn, roll.id)))


def _std_campaign_roll(roll) -> bool:
    """A standard 7e participant's own roll in its campaign (the Heal button's 7e case)."""
    return (roll.rules.ruleset != PULP and roll.luck_scope == "campaign" and roll.investigator_id is not None
            and roll.campaign_id is not None and roll.replaced_by is None and roll.opposed_of is None)


def heal_roll(roll):
    """The roll as its healing reads it: its First Aid or Medicine, in either position of a combined roll,
    at the lower of that skill's level and the verdict's (cocbot.rolls.combined.as_skill); None: none to heal with."""
    from cocbot.rolls.combined import as_skill
    return as_skill(roll, HEAL_SKILLS)


def offer_heal(conn, roll) -> bool:
    roll = heal_roll(roll)
    if roll is None or not ((_ours(conn, roll) or _std_campaign_roll(roll)) and roll.subject_kind == "skill"
            and roll.subject_key in HEAL_SKILLS and outcome(roll).passed and not heal_done(conn, roll.id)):
        return False
    return roll.luck_scope != "campaign" or bool(heal_candidates(conn, roll))


def heal_candidates(conn, roll):
    """In a campaign: the investigators the roll's healing can go to: the roller's own and every other active
    participant, those below their HP maximum only, the roller's own first."""
    from cocbot.campaigns.service import CampaignService, resource_max, resource_value
    svc = CampaignService(conn)
    rows = conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND status='active' "
                        "ORDER BY joined_at", (int(roll.campaign_id),)).fetchall()
    out = []
    for (iid,) in rows:
        inv = svc._view(svc._participant(roll.campaign_id, iid))
        hp, top = resource_value(inv, "hp"), resource_max(inv, "hp")
        if hp is not None and top is not None and hp < top:
            out.append(inv)
    from cocbot.pulp.states import DEAD, DYING, STABILISED, held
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
    from cocbot.i18n import Msg
    from cocbot.pulp.states import DYING, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO, held
    marked = {DYING, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO}
    if roll.campaign_id is None:
        from cocbot.campaigns.carried import in_force
        camp, marks = in_force(conn, int(target_id))
        if camp is not None or not marked & {m.state_key for m in marks}:
            return None
        return Msg("fx14m_heal_self_carried", name=roll.investigator_name or "?")
    if not marked & set(held(conn, roll.campaign_id, int(target_id))):
        return None
    return Msg("b14s_heal_self_marked", name=roll.investigator_name or "?")


def dying_ids(conn, campaign_id, people) -> set:
    """Which of ``people`` the bot holds as dying in the campaign."""
    from cocbot.pulp.states import DYING, held
    return {i.id for i in people if DYING in held(conn, campaign_id, i.id)}


def _int_note(conn, roll) -> str:
    """The INT roll's line on a failure, by the buttons roll_view gives its post (Luck, Push)."""
    from cocbot.combat_luck import on_a_post
    from cocbot.rolls.push import can_push
    from cocbot.rolls.service import RollService
    svc = RollService(conn)
    try:
        luck = svc.luck_status(roll.user_id, roll.id).eligible and not on_a_post(conn, roll)
    except CharacterError:
        luck = False
    push = can_push(svc, roll)
    return {(True, True): "b16s_int_note", (True, False): "fx16c_int_note_luck", (False, True): "fx16c_int_note_push",
            (False, False): "fx16c_int_note_none"}[(bool(luck), bool(push))]


def consequence_title(conn, roll, lang):
    """Outcomes where the ordinary success/failure heading alone would mislead."""
    if roll.subject_key == "INT":
        from cocbot.campaigns.sanity_day import int_record
        rec = int_record(conn, roll)
        if rec and not rec[4]:
            return render("tr2_int_safe", lang, name=roll.investigator_name or "?")
    if roll.rules.ruleset == PULP and offer_psychic(conn, roll):
        return render("tr2_power_wait", lang, title="{title}")


def result_lines(conn, roll, lang: str):
    """Lines the roll's message adds once a next step was taken on it."""
    out = [render("nb_fumble_ignored", lang)] if _done(conn, fumble_chain_key(conn, roll.id)) else []
    from cocbot.pulp.states import dying_roll_outcome, held_keys, names_text
    keys = held_keys(conn, roll.campaign_id, roll.investigator_id)       # informs; never refuses
    if roll.subject_key in ("SAN", "INT"):
        from cocbot.pulp.states import MAJOR_WOUND
        keys = tuple(k for k in keys if k != MAJOR_WOUND)
    dying = dying_roll_outcome(conn, roll.id) if roll.campaign_id is not None else None
    judged = judged_lines(conn, roll, lang)     # a judged roll's outcome, as it now stands
    if dying == "stale":        # the Dying mark no longer fitted; removed, nothing judged
        hp = conn.execute("SELECT old_value FROM campaign_events WHERE kind='dying_roll' AND ref_id=?",
                          (int(roll.id),)).fetchone()
        out.append(render("fx_x_dying_roll_stale", lang, name=roll.investigator_name or "?",
                          hp=hp[0] if hp else "?"))
    elif judged is not None:
        out += judged
    elif dying is not None:     # a dying hero's ordinary CON check was the dying roll
        out.append(render(f"s1_dying_roll_{dying}", lang, name=roll.investigator_name or "?"))
    elif keys and not _std_state_roll(roll, keys):
        out.append(render("s1_roll_line", lang, name=roll.investigator_name or "?", states=names_text(keys, lang)))
    from apps.discord_bot.pulp_psychic import roll_lines
    out += roll_lines(conn, roll, lang)     # the cost as it stands (or still owed after a failed roll)
    from cocbot.campaigns.sanity_day import int_record      # the loss's INT roll, said before any Luck
    rec = int_record(conn, roll) if (roll.subject_key or "").upper() == "INT" else None
    if roll.subject_key == "CON" and (judged is not None or dying in ("held", "died")):
        out.append(render("fx18v_regular", lang, target=roll.target))
    if rec is not None:             # a failure's line names only the Luck and Push its post carries
        code = "b16s_int_note_insane" if rec[4] else _int_note(conn, roll)
        out.append(render(code, lang, name=roll.investigator_name or "?"))
    if roll.subject_key == "telekinesis" and not outcome(roll).passed:     # armour is not pushed (P p. 85)
        from cocbot.rolls.push import can_push
        from cocbot.rolls.service import RollService
        if can_push(RollService(conn), roll):
            out.append(render("fx14l_tk_no_push", lang))
    out += fatal_lines(conn, roll, lang)
    out += psychic_warnings(conn, roll, lang)
    from cocbot.pulp.amnesia import held_at     # rolled while the hero's talents were suspended
    if roll.rules.ruleset == PULP and held_at(conn, roll.investigator_id, roll.created_at) is not None:
        out.append(render("am_roll_line", lang, name=roll.investigator_name or "?"))
    return out


def psychic_warnings(conn, roll, lang: str):
    """The same notice on a check's own post and on the answering side of a contest."""
    from cocbot.pulp.psychic import FAILED, costs, paid
    from cocbot.pulp.spend_warnings import psychic_untalented
    out = []
    if (roll.rules.ruleset == PULP and roll.subject_kind == "skill" and roll.subject_key in costs()
            and roll.replaced_by is None and outcome(roll).passed):
        payment = paid(conn, roll)
        if payment is None or payment.con != FAILED:
            out.append(render(f"fx18v_{roll.subject_key}", lang))
    if psychic_untalented(conn, roll):      # informs (the campaign history has it too); refuses nothing
        from cocbot.pulp.psychic import held_power
        power = held_power(conn, roll.investigator_id)
        if power == "":
            out.append(render("fx18s_unnamed_power", lang, name=roll.investigator_name or "?"))
        elif power:
            from cocbot.i18n import fallback_name, skill_names_by_lang
            by = skill_names_by_lang(conn)
            named = {k: {c: by[c].get(k) or fallback_name(k) for c in ("en", "zh")} for k in (power, roll.subject_key)}
            out.append(render("sw_s_psychic_other_campaign" if roll.campaign_id is not None else "sw_s_psychic_other",
                              lang, name=roll.investigator_name or "?", power=named[power],
                              what=named[roll.subject_key]))
        else:
            out.append(render("wn_psychic_line_campaign" if roll.campaign_id is not None else "wn_psychic_line", lang,
                              name=roll.investigator_name or "?"))
    return out


def judged_lines(conn, roll, lang: str):
    """The lines a judged CON roll (cocbot.pulp.judged), its push or its replacement carries: its
    outcome as it now stands (held, failed, or a failure undone by Luck, a push or a talent). None: none of these (the
    other lines apply; the psychic cost's CON roll is said by its cost's lines); a Pulp dying roll that was not undone
    keeps its own line (s1_dying_roll_*). These rolls may be pushed, so no line says otherwise."""
    from cocbot.pulp import judged as J
    if roll.campaign_id is None:
        return None
    name = roll.investigator_name or "?"
    rid = J.root_of(conn, roll)
    j = J.judged(conn, rid)
    if j is None:
        return None
    if j.undone_how is not None and (rid == roll.id or j.undone_by == roll.id):
        out = [render(_undone_code(j.kind), lang, name=name, how=render(f"sw_w_how_{j.undone_how}", lang))]
        if j.partial:
            out.append(render("sw_w_undo_partial", lang, name=name))
        return out
    if rid != roll.id:                  # a push or a replacement that did not make it a success
        return [render("sw_w_push_failed", lang, name=name)] if j.failed and not outcome(roll).regular_passed else None
    if j.kind == J.PSYCHIC:             # its outcome is in the cost's lines (pulp_psychic.roll_lines)
        return None
    tail: list = []
    if j.kind == J.DYING:
        if roll.rules.ruleset == PULP:
            return [render("s1_dying_roll_died", lang, name=name)] + tail if j.failed else None
        return [render("s1_dying_roll_held" if not j.failed else "sw_w_failed_dying", lang, name=name)] + tail
    return [render(f"sw_w_{'failed' if j.failed else 'held'}_{j.kind}", lang, name=name)] + tail


def _std_state_roll(roll, keys) -> bool:
    """A public CON check by a dying or stabilised 7e investigator in its campaign, which the bot reads as that
    state's roll (wound_views.after_check, or the state's own button): no "the Keeper's call" line on it."""
    from cocbot.pulp.states import DYING, STABILISED
    return (roll.rules.ruleset != PULP and not roll.private and roll.luck_scope == "campaign"
            and roll.subject_kind == "characteristic" and (roll.subject_key or "").upper() == "CON"
            and bool({DYING, STABILISED} & set(keys)))


FATAL_EVENT = "first_aid_fatal"     # a fumbled or failed pushed First Aid applied to a dying patient


def first_aid_roll(roll):
    """The roll as the fatal choice reads it: First Aid's own fumble first, else First Aid and the verdict
    agreeing (cocbot.rolls.combined.as_skill)."""
    from cocbot.rolls.combined import as_skill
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
    return conn.execute("SELECT kind, new_value FROM campaign_events WHERE kind IN (?, ?, ?) AND ref_id=? "
                        "AND reverted_by_event_id IS NULL",
                        (FATAL_EVENT, "fx17c2_died", "fx17c2_spared", roll.id)).fetchone()


def _fatal_patients(conn, roll):
    """One specific wound mark per patient. Standard First Aid leaves a temporary HP until Medicine."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.campaigns.standing import refusal
    from cocbot.pulp.states import DEAD, DYING, STABILISED, held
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
    from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
    from cocbot.rolls.service import RollService
    user = interaction.user.id
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
        kind = fatal_kind(conn, roll)
        from cocbot.campaigns.standing import pulp_changed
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
    from cocbot.campaigns.questions import finish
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
        from dataclasses import asdict
        self.details = dict(people={i: [n, asdict(m)] for i, (n, m) in people.items()},
                            kind=kind, direct=direct, reopened=reopened, user=user)
        if not reopened:
            self.ask(parent.db_path, "fatal.pick", "opener", user=user, campaign=roll.campaign_id,
                     roll=roll.id, data=self.details)

    def _current(self, conn, iid):
        from cocbot.characters.service import InvalidState
        from cocbot.rolls.service import RollService
        roll = RollService(conn)._get(self.roll_id)
        if (fatal_kind(conn, roll) != self.kind or roll.campaign_id != self.campaign_id
                or _fatal_result(conn, roll)):
            raise InvalidState(Msg("sw_w_fa_fatal_none"))
        if roll.rules.ruleset == PULP:
            from cocbot.campaigns.standing import require_pulp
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
        from cocbot.campaigns.service import CampaignService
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
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp.states import fatal_ruling
        from cocbot.ui.pulp_text import state_lines
        actor, cid = interaction.user.id, self.campaign_id
        try:
            with (question or self).answering(interaction, (iid, dies)) as conn:
                svc = CampaignService(conn)
                svc.require_keeper(actor, cid)
                roll, (name, mark) = self._current(conn, iid)
                changed = self.direct and _withdraw_fatal(conn, self.roll_id, actor, iid)
                changes = ()
                event = "fx17c2_spared"
                if dies:
                    event = FATAL_EVENT if self.kind in ("push", "fumble") else "fx17c2_died"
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
    from cocbot.rolls.service import RollService
    from cocbot.pulp.one_tx import one_tx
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
        from apps.discord_bot.views import PANEL_TIMEOUT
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


def offer_psychic(conn, roll) -> Optional[str]:
    """What the roll's "Pay the cost" button charges now ("1D6+1", "5", "varies"), or None."""
    from cocbot.pulp.psychic import offer
    return offer(conn, roll)


def psychic_label(charge: str, lang: str) -> str:
    from cocbot.pulp.psychic import CON, VARIES
    if charge == VARIES:
        return label("np_btn_pay_varies", lang, 80)
    if charge == CON:                   # the cost waits for its CON roll
        return label("ps_btn_con", lang, 80)
    return label("np_btn_pay", lang, 80, cost=charge)


def payment_text(p, lang: str, hp_now: Optional[int] = None, hp_max: Optional[int] = None) -> str:
    """The post: who paid what for which power, the dice, MP old -> new; what is still owed, if any."""
    from cocbot.pulp.psychic import VARIES
    if p.expr == VARIES:
        how = render("np_how_entered", lang)
    elif p.dice:
        how = f"{p.expr}: " + " + ".join(str(d) for d in p.dice) + (f" + {p.mod}" if p.mod else "")
    else:
        how = render("np_how_push", lang)
    if p.con:                           # more than the magic points left: the CON roll
        from apps.discord_bot.pulp_psychic import con_text
        return con_text(p, how, lang, hp_now, hp_max)
    lines = [render("np_paid", lang, name=p.investigator_name, skill=p.skill, how=how, cost=p.cost, old=p.old,
                    new=p.new)]
    if p.owed:
        lines.append(render("np_owed", lang, spent=p.spent, owed=p.owed))
    if p.power_failed:                  # a failed skill roll still costs (p. 83)
        lines.append(render("ps_power_failed", lang))
    return "\n".join(lines)


def ctx_for(db_path: str, interaction: discord.Interaction, lang: str) -> Ctx:
    return Ctx(db_path=db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
               channel_id=getattr(interaction, "channel_id", None))


def _same_hero(db_path: str, interaction: discord.Interaction, roll) -> Optional[str]:
    """None when the presser is the roller and still acts here with the roll's investigator, else the refusal code."""
    from cocbot.pulp.service import PulpService
    if roll is None or str(interaction.user.id) != str(roll.user_id):
        return "nb_not_yours"
    try:
        with get_conn(db_path) as conn:
            hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                  getattr(interaction, "channel_id", None))
    except CharacterError:
        return "nb_other_hero"
    return None if hero.inv.id == roll.investigator_id else "nb_other_hero"


async def _say(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


async def _redraw_roll(parent, message) -> None:
    """The roll's message drawn again (its line and buttons as they now stand)."""
    if message is None:
        return
    from apps.discord_bot.roll_views import roll_embed, roll_view
    from cocbot.rolls.service import RollService
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
    if roll is None:
        return
    if getattr(parent, "recovery", False):
        parent.message = message
        await drop_buttons(parent)
        return
    view = roll_view(parent.db_path, roll, parent.display_name, parent.lang)
    try:
        await message.edit(embed=roll_embed(parent.db_path, roll, parent.display_name, parent.lang, parent.extra_lines),
                           view=view)
        hold(view, message)
    except discord.HTTPException:
        log.warning("Could not redraw roll %s after its next step", parent.roll_id)


async def press_fumble(parent, interaction: discord.Interaction, lang: str) -> None:
    """The roller's /pulp shrug_fumble for this roll: the usual private confirmation, keyed to the roll so it is
    charged once; once confirmed the roll's message says the fumble was ignored."""
    from apps.discord_bot.pulp_views import start_spend
    from cocbot.rolls.service import RollService
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
        from cocbot.campaigns.standing import pulp_changed
        changed = roll and pulp_changed(conn, roll.campaign_id)
    if changed:
        await _say(interaction, render("fx17c_talent_rules", lang))
        return
    why = _same_hero(parent.db_path, interaction, roll)
    if why is not None:
        await _say(interaction, f"⚠️ {render(why, lang)}")
        return
    message = getattr(interaction, "message", None)

    async def then(_result) -> None:
        await _redraw_roll(parent, message)
    with get_conn(parent.db_path) as conn:
        key = fumble_chain_key(conn, roll.id)
    await start_spend(interaction, ctx_for(parent.db_path, interaction, lang), "ignore_fumble",
                      request_key=key, then=then)


async def press_heal(parent, interaction: discord.Interaction, lang: str) -> None:
    """The roller's investigator is healed as /pulp heal heals for this roll's skill, Extreme from the roll; in a
    campaign posted in the channel (and in its history), otherwise shown to the roller. Once per roll."""
    from apps.discord_bot.pulp_views import rng
    from cocbot.pulp.service import PulpService
    from cocbot.rolls.service import RollService
    from cocbot.ui.pulp_text import heal_text, split_message
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
    why = _same_hero(parent.db_path, interaction, roll)
    if why is not None:
        await _say(interaction, f"⚠️ {render(why, lang)}")
        return
    roll = heal_roll(roll)                      # the healing skill's own result and level
    if roll is None or not outcome(roll).passed:
        await _say(interaction, f"⚠️ {render('b16s_not_success', lang)}")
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
            await _say(interaction, f"⚠️ {render('nb_heal_done', lang)}")
            return
        if not people and own is not None:
            await _say(interaction, f"⚠️ {localize(own, lang)}")
            return
        if not people:
            await _say(interaction, f"⚠️ {render('nb_heal_nobody', lang)}")
            return
        pick = "tr2_aid_pick" if roll.subject_key == "first_aid" else "nb_heal_pick"
        await interaction.response.send_message(render(pick, lang), ephemeral=True,
                                                view=HealPickView(parent, roll, people, lang,
                                                                  getattr(interaction, "message", None)))
        return
    if roll.investigator_id is not None:        # outside a campaign, the carried marks hold
        with get_conn(parent.db_path) as conn:
            own = self_heal_refusal(conn, roll, roll.investigator_id)
        if own is not None:
            await _say(interaction, f"⚠️ {localize(own, lang)}")
            return
    try:
        with parent.heal_button.question.answering(interaction, "heal") as conn:
            current = heal_roll(RollService(conn)._get(roll.id))
            if (not current or current.state_version != roll.state_version or not outcome(current).passed
                    or _same_hero(parent.db_path, interaction, current)):
                raise InvalidState(Msg("roll_changed"))
            res = PulpService(conn).heal(interaction.user.id, roll.subject_key, rng(), extreme=extreme,
                                         guild_id=interaction.guild_id,
                                         channel_id=getattr(interaction, "channel_id", None),
                                         request_id=heal_key(roll.id))
    except CharacterError as e:
        await reply_error(interaction, e, ctx_for(parent.db_path, interaction, lang))
        return
    text = heal_text(res, lang)
    from apps.discord_bot.improvement_views import heal_tick_hint
    text += heal_tick_hint(parent.db_path, roll.id, lang)
    if res.replayed:
        await _say(interaction, f"{render('pp_replayed', lang)}\n{text}")
        return
    from apps.discord_bot.pulp_cog import send_parts
    await send_parts(interaction, text, public=res.campaign_id is not None)
    await _redraw_roll(parent, getattr(interaction, "message", None))


def heal_other(conn, user_id: object, channel_id: object, roll_id: int, target_id: int, rng):
    """The roll's healing given to one active participant of its campaign (the roller's own investigator or another),
    through the campaign's writer with the roller as actor: a history line for the HP and one that keys the healing to
    the roll, so a roll heals once. Returns (QuickResult, dice)."""
    from cocbot.pulp.one_tx import one_tx
    with one_tx(conn) as tx:
        return _heal_other(tx, user_id, channel_id, roll_id, target_id, rng)


def _heal_other(conn, user_id, channel_id, roll_id, target_id, rng):
    from cocbot.campaigns.quick_adjust import quick_adjust
    from cocbot.characters.service import InvalidState, NotFound
    from cocbot.i18n import Msg
    from cocbot.rolls.service import RollService
    roll = RollService(conn)._get(int(roll_id))
    if roll is None or roll.luck_scope != "campaign" or str(roll.user_id) != str(user_id):
        raise NotFound(Msg("roll_not_found"))
    roll = heal_roll(roll)                      # the healing skill's own result and level
    if roll is None:
        raise InvalidState(Msg("b16s_not_success"))
    extreme = outcome(roll).extreme
    # the 7e amounts and states (cocbot.campaigns.wounds), by the campaign's ruleset now, whatever it was when
    # the skill was rolled
    from cocbot.campaigns.service import CampaignService
    std = CampaignService(conn).channel_rules(roll.campaign_id)[1].ruleset != PULP
    from cocbot.campaigns import wounds
    # (Pulp Cthulhu p. 67, Keeper Rulebook p. 65): in Pulp, a Medicine success for a hero who had
    # Medicine's follow-up since their last hit is that day's +1 to natural healing, not another 1D4.
    # One count with `/pulp heal medicine` (cocbot.pulp.judged.medicine_point): once a game day, reverted heals not
    # counted; refused in words otherwise
    day_point = None
    pulp_med = not std and roll.subject_key == "medicine"
    if pulp_med:
        from cocbot.pulp.judged import medicine_point
        from cocbot.campaigns.service import CampaignService as _CS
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
        from cocbot.pulp.states import DEAD, DYING, held        # (pp. 66-67)
        marks = held(svc.conn, roll.campaign_id, view.id)
        if DEAD in marks:
            raise InvalidState(Msg("sw_w_heal_dead", name=view.name))
        own = self_heal_refusal(svc.conn, roll, view.id)        # read again under the write lock
        if own is not None:
            raise InvalidState(own)
        if not std and roll.subject_key == "medicine" and DYING in marks:
            raise InvalidState(Msg("sw_w_heal_dying_medicine", name=view.name))
        if pulp_med:                                    # read again under the write lock
            from cocbot.pulp.judged import medicine_point
            if (medicine_point(svc.conn, roll.campaign_id, view.id, view.name) is None) != (day_point is None):
                raise InvalidState(Msg("fxcls_med_changed", name=view.name))
        if std:
            wounds.refuse_heal(svc.conn, roll.campaign_id, view, roll.subject_key)
        return ctx.campaign, view

    def after(svc, camp, inv, changes) -> None:
        svc._log(camp.id, user_id, HEAL_EVENT, inv.id, "heal", "medicine_point" if day_point else None,
                 roll.subject_label, ref_id=roll.id)

    from cocbot.pulp.states_std import healing
    with healing(roll.subject_key if std else None):
        res = quick_adjust(conn, user_id, resolve, {"hp": f"+{h.amount}"}, reason=roll.subject_label, after=after)
    return res, h.dice, day_point


class HealPickView(Question, OwnedView):
    """In a campaign: the roller picks whom the roll heals; the healing is posted in the channel."""

    def __init__(self, parent, roll, people, lang: str, roll_message=None):
        super().__init__(Ctx(db_path=parent.db_path, owner_id=int(roll.user_id), guild_id=roll.guild_id, lang=lang,
                             channel_id=roll.channel_id))
        from cocbot.campaigns.service import resource_max, resource_value
        self.parent, self.roll_id, self.lang, self.roll_message = parent, roll.id, lang, roll_message
        self.healer, self.skill = roll.investigator_name or "?", roll.subject_label
        self.parent_skill = roll.subject_key            # first_aid / medicine
        self.used = False
        with get_conn(parent.db_path) as conn:
            dying = dying_ids(conn, roll.campaign_id, people)
        with get_conn(parent.db_path) as conn:
            from cocbot.pulp.states import STABILISED, held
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
        from apps.discord_bot.pulp_views import rng
        from cocbot.ui.quick_adjust_text import result_text
        if self.used:
            await _say(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return
        values = getattr(self.select, "values", None) or []
        if not values:
            return
        std_med = False                                 # a 7e Medicine is asked as First Aid is
        if self.parent_skill == "medicine":
            from cocbot.campaigns.service import CampaignService
            from cocbot.rolls.service import RollService
            with get_conn(self.parent.db_path) as conn:
                roll = RollService(conn)._get(self.roll_id)
                std_med = roll is not None and CampaignService(conn).channel_rules(roll.campaign_id)[1].ruleset != PULP
        if self.parent_skill == "first_aid" or std_med:     # the same injuries again: warned, not refused
            from cocbot.pulp.judged import first_aid_before
            from cocbot.rolls.service import RollService
            with get_conn(self.parent.db_path) as conn:
                roll = RollService(conn)._get(self.roll_id)
                before = (first_aid_before(conn, roll.campaign_id, int(values[0]), self.parent_skill)
                          if roll is not None else None)
                name = next((o.label for o in self.select.options if o.value == values[0]), "?")
                from cocbot.campaigns.service import CampaignService
                p = CampaignService(conn)._participant(roll.campaign_id, int(values[0])) if roll else None
                if p is not None:
                    name = CampaignService(conn)._view(p).name
            if before is not None:
                self.used = True
                await interaction.response.edit_message(
                    content=render("cs_s_medicine_again" if std_med else "sw_w_first_aid_again", self.lang, name=name,
                                   id=before[0], healer=before[1]),
                    view=_AgainView(self, int(values[0])))
                return
        self.used = True
        await self._give(interaction, int(values[0]))

    async def _give(self, interaction: discord.Interaction, target_id: int, question=None) -> None:
        from apps.discord_bot.pulp_views import rng
        from cocbot.ui.quick_adjust_text import result_text
        try:
            with (question or self).answering(interaction, target_id) as conn:
                res, dice, day_point = heal_other(conn, interaction.user.id, getattr(interaction, "channel_id", None),
                                       self.roll_id, target_id, rng())
        except CharacterError as e:
            self.used = False
            await reply_error(interaction, e, ctx_for(self.parent.db_path, interaction, self.lang))
            return
        self.stop()
        how = " + ".join(str(d) for d in dice) if dice else render("sw_w_how_max", self.lang)    # no "()"
        if day_point is not None:               # the day's Medicine point (Pulp Cthulhu p. 67)
            how = render("cs_s_how_day_point", self.lang)
        std = res.ruleset != PULP               # the 7e amounts, the rules said, the stabilised's button
        if std:
            from apps.discord_bot.wound_views import heal_how
            how = heal_how(dice, self.lang)
        from cocbot.pulp.states import dying_removed
        note = ("fx17c_emergency" if self.parent_skill == "first_aid" and dying_removed(res.states)
                else f"s3_note_{self.parent_skill}")
        text = "\n".join([render("nb_healed", self.lang, healer=self.healer, skill=self.skill,
                                 name=res.investigator.name, how=how)]
                         + [render("s1_stabilised", self.lang, name=c.name) for c in dying_removed(res.states)]
                         + [result_text(res, self.lang)]
                         + ([render(note, self.lang)] if std else [])
                         + ([render("fxcls_med_point_note", self.lang, name=res.investigator.name,
                                    source=day_point)] if day_point is not None else []))
        from apps.discord_bot.improvement_views import heal_tick_hint
        text += heal_tick_hint(self.parent.db_path, self.roll_id, self.lang)
        view = dying_view(self.parent.db_path, res.states, self.lang, f"heal:{self.roll_id}") if std else None
        if std:
            from cocbot.pulp.states import MAJOR_WOUND, UNCONSCIOUS_ZERO, held_keys, names_text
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
            await interaction.followup.send(f"{render('pp_post_failed', self.lang)}\n{text}"[:2000], ephemeral=True)
        await _redraw_roll(self.parent, self.roll_message)


def wake_view(db_path: str, campaign_id: Optional[int], investigator_id: int, name: str, lang: str):
    """A WakeView when the healed participant still holds the Unconscious a failed CON roll set (a heal
    changes no mark by itself: the bot's reading of K pp. 65, 69, where a success can rouse them); None otherwise."""
    if campaign_id is None:
        return None
    from cocbot.pulp.states import UNCONSCIOUS_CON, held
    with get_conn(db_path) as conn:
        h = held(conn, campaign_id, investigator_id).get(UNCONSCIOUS_CON)
        since = _hp_line(conn, campaign_id, investigator_id)      # the heal that draws the press
    return None if h is None else WakeView(db_path, lang, campaign_id, investigator_id, name, h.condition_id, since)


def _hp_line(conn, campaign_id: int, investigator_id: int) -> int:
    """The newest hit point line of the participant (0: none)."""
    r = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND "
                     "field='hp'", (int(campaign_id), int(investigator_id))).fetchone()
    return int(r[0] or 0)


def wake_refusal(conn, campaign_id: int, investigator_id: int, since: int, name: str) -> Optional[Msg]:
    """Why an old Wakes up no longer applies, read at the press: the patient at 0 hit points, Dying,
    Dead or Unconscious from 0 now, or hit since the heal its post was for (a later loss of hit points that stands)."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp.states import DEAD, DYING, UNCONSCIOUS_ZERO, held
    p = CampaignService(conn)._participant(campaign_id, investigator_id)
    if (p is None or p.hp is None or int(p.hp) <= 0
            or {DEAD, DYING, UNCONSCIOUS_ZERO} & set(held(conn, campaign_id, investigator_id))):
        return Msg("fx16c_wake_down", name=name)
    hit = conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND event_id>? AND "
                       "field='hp' AND reverted_by_event_id IS NULL AND ((kind='hp_hit' AND old_value!='ignore') OR (kind='resource' AND "
                       "CAST(new_value AS INTEGER) < CAST(old_value AS INTEGER))) LIMIT 1",
                       (int(campaign_id), int(investigator_id), int(since))).fetchone()
    return None if hit is None else Msg("fx16c_wake_hurt", name=name)


class WakeView(QuestionView):
    """On a heal's post, "Wakes up" for the campaign's Keepers: removes the Unconscious mark the post
    named (by its id, through the Keeper panel's own writer), once; refused in words when it is no longer held."""

    def __init__(self, db_path: str, lang: str, campaign_id: int, investigator_id: int, name: str, condition_id: int,
                 since: int = 0):
        from apps.discord_bot.views import PANEL_TIMEOUT
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.campaign_id, self.investigator_id = db_path, lang, campaign_id, investigator_id
        self.name, self.condition_id, self.message = name, int(condition_id), None
        self.since = int(since)         # the heal's hit point line; a hit after it ends the press
        self.wake_button = discord.ui.Button(label=label("b16s_btn_wake", lang, 80), emoji="☀️",
                                             style=discord.ButtonStyle.primary)
        self.wake_button.callback = self._wake  # type: ignore[assignment]
        self.add_item(self.wake_button)
        self.ask(db_path, "wake", "keeper", campaign=campaign_id, investigator=investigator_id,
                 condition=condition_id, event=since or None, data=dict(name=name, since=since))

    async def on_timeout(self) -> None:
        await drop_buttons(self)

    async def _wake(self, interaction: discord.Interaction) -> None:
        from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
        ctx = ctx_for(self.db_path, interaction, self.lang)
        with get_conn(self.db_path) as conn:
            keeper = CampaignService(conn).role_of(self.campaign_id, interaction.user.id) in KEEPER_ROLES
            here = conn.execute("SELECT 1 FROM campaign_conditions WHERE condition_id=? AND investigator_id=? AND "
                                "removed_at IS NULL", (self.condition_id, int(self.investigator_id))).fetchone()
            why = wake_refusal(conn, self.campaign_id, self.investigator_id, self.since, self.name)
        if not keeper:
            await _say(interaction, f"⚠️ {render('nt_keeper_only', self.lang)}")
            return
        if here is None:
            await _say(interaction, f"⚠️ {render('b16s_wake_gone', self.lang, name=self.name)}")
            return
        if why is not None:
            await _say(interaction, f"⚠️ {localize(why, self.lang)}")
            return
        try:
            with self.answering(interaction, "wake") as conn:
                why = wake_refusal(conn, self.campaign_id, self.investigator_id, self.since, self.name)
                if why:
                    from cocbot.characters.service import InvalidState
                    raise InvalidState(why)
                CampaignService(conn).remove_condition(interaction.user.id, self.campaign_id, self.condition_id,
                                                       render("b16s_wake_reason", "en")[:200])
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        self.wake_button.disabled = True
        self.stop()
        await announcer.post(interaction, render("b16s_woke", self.lang, name=self.name))
        message = getattr(interaction, "message", None) or self.message
        if message is not None:
            try:
                await message.edit(view=shown_view(self))
            except discord.HTTPException:
                log.warning("Could not disable Wakes up")


class _AgainView(Question, OwnedView):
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
            await reply_error(interaction, exc, self.ctx)
            return
        self.stop()
        self.pick.used = False
        await interaction.response.edit_message(content=render("kp_cancelled", self.pick.lang), view=None)


async def _psychic_pay(parent, interaction: discord.Interaction, lang: str, amount: object = None, question=None) -> None:
    from cocbot.pulp.psychic import AlreadyPaid, pay
    from cocbot.rolls.service import RollService
    try:
        with (question.answering(interaction, "pay") if question else get_conn(parent.db_path)) as conn:
            roll = RollService(conn)._get(parent.roll_id)
            p = pay(conn, interaction.user.id, interaction.guild_id, getattr(interaction, "channel_id", None),
                    parent.roll_id, amount, reason=render("np_reason", lang, skill=roll.subject_label if roll else "?",
                                                          id=parent.roll_id))
    except AlreadyPaid as e:
        await _already(parent, interaction, e.payment, lang)
        return
    except CharacterError as e:
        ctx = ctx_for(parent.db_path, interaction, lang)
        await reply_error(interaction, e, ctx)
        return
    if p.pending:                       # more than the magic points left: nothing taken, "Roll CON"
        from apps.discord_bot.pulp_psychic import show_pending
        await show_pending(parent, interaction, p, lang, bool(roll.private))
    else:
        from apps.discord_bot.pulp_psychic import _send
        await _send(interaction, payment_text(p, lang), bool(roll.private))
    await _redraw_roll(parent, parent_message(parent, interaction))


async def _already(parent, interaction: discord.Interaction, p, lang: str) -> None:
    """The cost was paid, or waits for its CON roll: then its post again, with "Roll CON", to the roller."""
    if p.pending:
        from apps.discord_bot.pulp_psychic import show_pending
        await show_pending(parent, interaction, p, lang, True)
        return
    await _say(interaction, f"{render('ps_settled' if p.con else 'np_already', lang)}\n{payment_text(p, lang)}")


def parent_message(parent, interaction: discord.Interaction):
    """The roll's message: the one pressed, or, from the amount form, the one its button was on."""
    return getattr(parent, "psychic_message", None) or getattr(interaction, "message", None)


class PsychicAmountModal(QuestionModal):
    """The amount of a cost that varies (Telekinesis), in one line."""

    def __init__(self, parent, lang: str):
        from cocbot.pulp.psychic import AMOUNT_MAX
        super().__init__(title=label("np_modal_title", lang, 45))
        self.parent, self.lang = parent, lang
        self.amount = self.add_text(label("np_modal_field", lang, 45, max=AMOUNT_MAX), required=True, max_length=2)
        from cocbot.rolls.service import RollService
        with get_conn(parent.db_path) as conn:
            roll = RollService(conn)._get(parent.roll_id)
        self.ask(parent.db_path, "psychic.amount", "opener", roll=roll.id, amounts=("mp",), user=roll.user_id,
                 campaign=roll.campaign_id, investigator=roll.investigator_id)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _psychic_pay(self.parent, interaction, self.lang, str(self.amount.value), self)


async def press_psychic(parent, interaction: discord.Interaction, lang: str) -> None:
    """The roller pays the power's cost: rolled now, or, for a cost that varies, the amount the form asks."""
    from cocbot.pulp.psychic import AlreadyPaid, needs_amount
    try:
        with get_conn(parent.db_path) as conn:
            ask = needs_amount(conn, interaction.user.id, parent.roll_id)
    except AlreadyPaid as e:
        await _already(parent, interaction, e.payment, lang)
        return
    except CharacterError as e:
        await reply_error(interaction, e, ctx_for(parent.db_path, interaction, lang))
        return
    if ask:
        parent.psychic_message = getattr(interaction, "message", None)
        await interaction.response.send_modal(PsychicAmountModal(parent, lang))
        return
    await _psychic_pay(parent, interaction, lang, question=getattr(parent.psychic_button, "question", None))


async def post_check(interaction: discord.Interaction, db_path: str, subject: str, lang: str) -> bool:
    """An ordinary /check of ``subject`` for the presser, posted as /check posts it (with its usual buttons). False:
    refused, nothing rolled."""
    return await post_check_roll(interaction, db_path, subject, lang) is not None


async def post_check_roll(interaction: discord.Interaction, db_path: str, subject: str, lang: str,

                          dying_roll: bool = True, judge=None, bare_line: Optional[str] = None, question=None,
                          near_death=False):
    """post_check, returning the roll posted (None: refused, nothing rolled). CON rolls and Roll
    INT read its result. dying_roll False: the roll is never read as a dying hero's CON roll (a wound's Roll CON).
    judge, called with the roll before it is drawn, writes what the roll's result sets, so the roll's
    own text and buttons already show the judgement (it must not raise)."""
    from apps.discord_bot.roll_views import CheckArgs, run_check
    try:
        from contextlib import nullcontext
        with (question.answering(interaction, "roll") if question else nullcontext()) as tx:
            _, out = run_check(db_path, interaction.user.id, interaction.guild_id, getattr(interaction, "channel_id", None),
                               CheckArgs(subject), lang, None, judge_dying=dying_roll,
                               question_subject=getattr(question, "roll_subject", None),
                               tx=tx, judge_hit=judge if subject == "CON" else None)
            if judge is not None and subject != "CON":
                judge(out.roll)
    except CheckTargetError as e:
        await _say(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return None
    except CharacterError as e:
        await reply_error(interaction, e, ctx_for(db_path, interaction, lang))
        return None
    roll = out.roll
    return await post_stored_check(interaction, db_path, roll, lang, bare_line, near_death=near_death)


async def post_stored_check(interaction, db_path, roll, lang, bare_line=None, *, near_death=False):
    """Draw the stored roll after its judgement commits."""
    from apps.discord_bot.roll_views import roll_embed, roll_view
    if near_death and outcome(roll).passed:
        bare_line = render("tr2_near_pass", lang)
    if bare_line is not None:       # a roll posted without Luck or Push, the line saying why
        kwargs = {"embed": roll_embed(db_path, roll, interaction.user.display_name, lang, extra_lines=[bare_line],
                                      buttons=False)}
        if roll.private:
            kwargs["ephemeral"] = True
        await interaction.response.send_message(**kwargs)
        return roll
    kwargs = {"embed": roll_embed(db_path, roll, interaction.user.display_name, lang)}
    view = roll_view(db_path, roll, interaction.user.display_name, lang)
    if near_death and view and view.sanity_button:
        view.sanity_button.label = label("tr2_near_fail", lang, 80)
    if view is not None:
        kwargs["view"] = view
    if roll.private:
        kwargs["ephemeral"] = True
    hold(view, await interaction.response.send_message(**kwargs))
    return roll


def hold(view, sent) -> None:
    """Keep the posted message on its view (``view.message``), so the buttons can be removed when the view times out.
    ``sent``: what sending returned (a message, or an interaction callback holding one); a private message is not
    held (it cannot be edited once its interaction has expired)."""
    msg = getattr(sent, "resource", sent)
    if view is None or msg is None or not hasattr(msg, "edit") or not hasattr(msg, "id"):
        return
    from apps.discord_bot.questions import posted
    posted(view, msg)
    if getattr(getattr(msg, "flags", None), "ephemeral", False):
        return
    channel = getattr(msg, "channel", None)
    partial = getattr(channel, "get_partial_message", None)      # edited with the bot's own token, at any time
    view.message = partial(msg.id) if partial is not None else msg
    from apps.discord_bot.roll_views import LuckButtonView, _public_rolls
    if isinstance(view, LuckButtonView) and not view.private:
        _public_rolls[view.db_path, view.roll_id] = view


async def drop_buttons(view) -> None:
    """A next-step view timed out: its buttons are removed from the message it holds, if any."""
    message = getattr(view, "message", None)
    if message is None:
        return
    from apps.discord_bot.questions import has_open_question
    if has_open_question(view):
        return
    # The fight can outlast Luck, Apply and the other actions on the same post.
    keep = None
    if getattr(view, "run_buttons", None):
        from cocbot.pulp.runs import QUIET_SECONDS
        if view.timeout and view.timeout < QUIET_SECONDS:
            keep = announcer.View(timeout=QUIET_SECONDS - view.timeout)
            for button in view.run_buttons:
                view.remove_item(button)
                keep.add_item(button)
    try:
        await message.edit(view=keep)
    except discord.HTTPException:
        log.warning("Could not remove expired next-step buttons")


def shown_view(view):
    """The view a message shows for ``view``: the JoinedView it is part of, else itself (a press that
    disables its own buttons redraws the message with this, so the other part's buttons stay)."""
    return getattr(view, "joined", None) or view


class JoinedView(announcer.View):
    """Two views' buttons on one message (a change that marks a hero dying and loses Sanity at once). Each
    button keeps its own view's interaction_check (run before its callback), callback and on_error, and a press that
    closes its own view redraws the message with this whole view (shown_view). Each part keeps its own life:
    a part whose timeout is shorter than the post's loses its buttons when its own time is up (counted from the
    post, not from the last press), and a part that lives until a restart (timeout None) keeps the post's buttons
    alive that long. Each part's buttons go on a row of their own, in the order given."""

    def __init__(self, parts):
        timeouts = [p.timeout for p in parts if p.timeout is not None]
        forever = any(p.timeout is None for p in parts)
        super().__init__(timeout=None if forever or not timeouts else max(timeouts))
        self.message = None
        self.parts = tuple(parts)
        self._part_of = {}
        for n, part in enumerate(self.parts):
            part.joined = self
            for item in list(part.children):
                if item.row is None:
                    item.row = n                # each part on its own row (the first part first)
                self._part_of[id(item)] = part
                inner = item.callback

                async def run(interaction: discord.Interaction, _part=part, _inner=inner) -> None:
                    if await _part.interaction_check(interaction):
                        await _inner(interaction)
                item.callback = run  # type: ignore[assignment]
                self.add_item(item)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:                    # built outside the event loop: the post's own timeout only
            loop = None
        for part in self.parts:
            if loop is not None and part.timeout is not None and part.timeout != self.timeout:
                loop.call_later(part.timeout, lambda p=part: asyncio.ensure_future(self.expire(p)))

    async def expire(self, part) -> None:
        """One part's time is up: its buttons leave the post, the others' stay (none left: the post has none)."""
        if self.is_finished():
            return
        mine = [i for i in self.children if self._part_of.get(id(i)) is part]
        if not mine:
            return
        for item in mine:
            self.remove_item(item)
        if not self.children:
            self.stop()
        if self.message is not None:
            try:
                await self.message.edit(view=self if self.children else None)
            except discord.HTTPException:
                log.warning("Could not remove a joined post's expired buttons")

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:  # type: ignore[override]
        part = self._part_of.get(id(item))
        if part is not None:
            await part.on_error(interaction, error, item)
        else:
            await super().on_error(interaction, error, item)

    async def on_timeout(self) -> None:
        await drop_buttons(self)


def join_views(*views):
    """One view for one post from the views given (None ones left out): None when there is none, the view
    itself when there is one, else a JoinedView of them, in the order given. Raises ValueError when their buttons
    cannot fit one message (25 items, five rows): never one view silently in place of the other."""
    parts = [v for v in views if v is not None]
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    if sum(len(p.children) for p in parts) > 25:
        raise ValueError("the joined buttons do not fit one message")
    return JoinedView(parts)


class _OnceView(Question, OwnedView):
    """The owner's buttons on a posted result; the first press of any of them that acts closes them all. A refused
    press uses nothing up. ``about``: (investigator id, name) the result was about; a press while the owner acts
    with another investigator is refused."""

    def __init__(self, ctx: Ctx, about: Optional[tuple] = None):
        super().__init__(ctx)
        self.used = False
        self.about = about
        self.message = None
        self.keeper_campaign: Optional[int] = None     # a Keeper of this campaign may press for the player

    async def on_timeout(self) -> None:
        await drop_buttons(self)

    def by_keeper(self, interaction: discord.Interaction) -> bool:
        """The presser is not the player but a Keeper or assistant of the campaign the buttons allow."""
        if self.keeper_campaign is None or str(interaction.user.id) == str(self.ctx.owner_id):
            return False
        from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
        with get_conn(self.ctx.db_path) as conn:
            return CampaignService(conn).role_of(self.keeper_campaign, interaction.user.id) in KEEPER_ROLES

    async def interaction_check(self, interaction: discord.Interaction) -> bool:  # type: ignore[override]
        if self.keeper_campaign is None:
            return await super().interaction_check(interaction)
        return True                             # the button itself answers who may press (run)

    def precheck(self) -> Optional[str]:
        """Why the buttons no longer apply at all, read before anything else (None: they may)."""
        return None

    def _switched(self, interaction: discord.Interaction) -> Optional[str]:
        if self.about is None:
            return None
        from cocbot.pulp.service import PulpService
        try:
            with get_conn(self.ctx.db_path) as conn:
                hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                      getattr(interaction, "channel_id", None))
            if hero.inv.id == self.about[0]:
                return None
        except CharacterError:
            pass
        return render("nb_switched", self.ctx.lang, name=self.about[1])

    def close_on(self, message):
        """A ``then`` for a confirmation opened by one of these buttons: once it is confirmed, the buttons are used up
        (a Cancel leaves them live)."""
        async def then(_result) -> None:
            self.used = True
            for item in self.children:
                if hasattr(item, "disabled"):
                    item.disabled = True        # type: ignore[attr-defined]
            self.stop()
            if message is not None:
                try:
                    await message.edit(view=shown_view(self))
                except discord.HTTPException:
                    log.warning("Could not disable a next-step button")
        return then

    def button(self, code: str, emoji: str, cb, **params) -> discord.ui.Button:
        b = discord.ui.Button(label=label(code, self.ctx.lang, 80, **params), emoji=emoji,
                              style=discord.ButtonStyle.primary)

        async def run(interaction: discord.Interaction) -> None:
            keeper = self.by_keeper(interaction)
            if (self.keeper_campaign is not None and not keeper
                    and str(interaction.user.id) != str(self.ctx.owner_id)):     # in plain words
                await _say(interaction, f"⚠️ {render('sw_w_not_yours_keeper', self.ctx.lang)}")
                return
            if self.used:
                await _say(interaction, f"⚠️ {render('nb_used', self.ctx.lang)}")
                return
            from apps.discord_bot.post_gate import refused     # an ended campaign, a hero gone
            closed = refused(self.ctx.db_path, interaction, lambda: (
                getattr(self, "campaign_id", None) or self.keeper_campaign, self.about[0] if self.about else None))
            if closed is not None:
                await _say(interaction, closed)
                return
            why = self.precheck()               # the reason for the button, read now
            pinned_roll = getattr(self, "roll_subject", None) and b is getattr(self, "con_button", None)
            if why is None and not keeper and not pinned_roll:
                why = self._switched(interaction)
            if why is not None:
                await _say(interaction, f"⚠️ {why}")
                return
            self.used = True                    # taken now: a second press while this one runs is refused
            message = getattr(interaction, "message", None)
            if message is not None and self.message is None:
                self.message = message
            if await cb(interaction) is False:  # refused: nothing used up
                self.used = False
                return
            for item in self.children:
                if hasattr(item, "disabled"):
                    item.disabled = True        # type: ignore[attr-defined]
            self.stop()
            if message is not None:
                try:
                    await message.edit(view=shown_view(self))      # the whole joined view, if any
                except discord.HTTPException:
                    log.warning("Could not disable a next-step button")
        b.callback = run  # type: ignore[assignment]
        self.add_item(b)
        return b


# the Keeper-rolled line by the buttons its post carries: (Luck, Push) -> its code
_KEEPER_LINES = {
    "party": {(True, True): "b15j_keeper_rolled", (True, False): "b16p1_keeper_rolled_luck",
              (False, True): "b16p1_keeper_rolled_push", (False, False): "b16p1_keeper_rolled_none"},
    "con": {(True, True): "fx16c_keeper_con_both", (True, False): "b14l_keeper_rolled",
            (False, True): "fx16c_keeper_con_push", (False, False): "fx16c_keeper_con_none"},
    "b16s_keeper_rolled_int": {(True, True): "b16s_keeper_rolled_int", (True, False): "fx16c_keeper_int_luck",
                               (False, True): "fx16c_keeper_int_push", (False, False): "fx16c_keeper_int_none"},
}


async def keeper_con_roll(interaction: discord.Interaction, db_path: str, campaign_id: int, investigator_id: int,
                          lang: str, judge=None, dying_roll: bool = False, args=None, line_code: Optional[str] = None, question=None):
    """A Keeper or assistant presses a participant's CON button for them. It is the investigator's
    own CON check (its roller is the participant's player, Keeper Rulebook p. 99 "own rolls"; the bot's reading), rolled
    at the Keeper's press with the participant's values in the campaign, judged as the player's would be (judge, before
    it is drawn; dying_roll: read as the dying roll) and posted at once with the roll's own buttons, so the player may
    spend Luck on it afterwards (the Keeper never can: the Luck button answers its roller only). Returns the roll (None:
    refused, said). args, another check made the same way (a party prompt's roll for an absent player);
    a weapon-skill roll with no weapon picked raises PickNeeded, rolling nothing (weapon_pick_views.picking asks)."""
    from apps.discord_bot.roll_views import CheckArgs, RequestGone, roll_embed, roll_view, run_check
    from cocbot.ui.keeper_text import mention
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT user_id FROM campaign_investigators WHERE campaign_id=? AND investigator_id=?",
                         (int(campaign_id), int(investigator_id))).fetchone()
    if r is None:
        await _say(interaction, f"⚠️ {render('not_in_campaign', lang)}")
        return None
    try:
        from contextlib import nullcontext
        with (question.answering(interaction, "roll") if question else nullcontext()) as tx:
            _, out = run_check(db_path, r[0], interaction.guild_id, getattr(interaction, "channel_id", None),
                               args or CheckArgs("CON"), lang, None, pin=(int(campaign_id), int(investigator_id)),
                               question_subject=getattr(question, "roll_subject", None),
                               judge_dying=dying_roll, standard_actor=interaction.user.id if args and args.prompted else None,
                               tx=tx, judge_hit=judge if args is None else None)
            if judge is not None and args is not None:
                if args.prompted:
                    judge(out.roll, out.wound)
                else:
                    judge(out.roll)
    except RequestGone:                 # pressed outside the campaign's channels: the player's roll is made only there
        await _say(interaction, f"⚠️ {render('b14l_rec_channel', lang)}")
        return None
    except CheckTargetError as e:
        await _say(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return None
    except CharacterError as e:
        from apps.discord_bot.ammo_views import empty_reply     # Reload for the Keeper too
        if not await empty_reply(db_path, interaction, e, lang, player=r[0], campaign_id=int(campaign_id)):
            await reply_error(interaction, e, ctx_for(db_path, interaction, lang))
        return None
    roll = out.roll
    view = roll_view(db_path, roll, interaction.user.display_name, lang)
    # every line names only the Luck and Push buttons this post carries (the party
    # prompt's, the CON buttons', and the line of the caller's own for the INT roll)
    kids = list(getattr(view, "children", None) or [])
    luck = getattr(view, "luck_button", None) in kids if kids else False
    push = getattr(view, "push_button", None) in kids if kids else False
    family = _KEEPER_LINES.get(line_code or ("party" if args is not None else "con"))
    code = family[(luck, push)] if family is not None else line_code
    line = render(code, lang, name=roll.investigator_name or "?", keeper=mention(interaction.user.id),
                  player=mention(r[0]))
    embed = roll_embed(db_path, roll, interaction.user.display_name, lang, extra_lines=[line])
    kwargs = {"embed": embed, "allowed_mentions": discord.AllowedMentions.none()}
    if view is not None:
        kwargs["view"] = view
    changes = announcer.Receipt()
    changes.attach(embed)
    hold(view, await interaction.response.send_message(**kwargs))
    changes.claim()
    if args is not None:            # a list weapon not on the player's sheet: asked of the Keeper
        from apps.discord_bot.weapon_pick_views import offer_add_for
        await offer_add_for(db_path, interaction, roll, lang, player=r[0], campaign_id=int(campaign_id))
    return roll


async def con_roll_for(view, interaction: discord.Interaction, campaign_id: Optional[int],
                       investigator_id: Optional[int], judge=None, dying_roll: bool = False):
    """A state's CON button: the player's ordinary check (post_check_roll), or, pressed by a Keeper of the
    campaign, the same check rolled for them (keeper_con_roll; still the player's roll, Luck theirs)."""
    if campaign_id is not None and investigator_id is not None and view.by_keeper(interaction):
        return await keeper_con_roll(interaction, view.ctx.db_path, campaign_id, investigator_id, view.ctx.lang, judge,
                                     dying_roll=dying_roll, question=view)
    return await post_check_roll(interaction, view.ctx.db_path, "CON", view.ctx.lang, dying_roll=dying_roll,
                                 judge=judge, question=view)


async def after_con(db_path: str, interaction: discord.Interaction, roll, lang: str) -> None:
    """A typed CON check that was read as the CON roll to stay conscious (cocbot.pulp.states.
    judge_con_roll) and failed: its follow-up carries Stay conscious (Luck), as the wound's Roll CON does on a failure.
    Nothing otherwise; a failure here leaves the roll and the mark as they stand."""
    try:
        from cocbot.pulp import judged as J
        from cocbot.pulp.states import UNCONSCIOUS_CON, held
        with get_conn(db_path) as conn:
            j = J.judged(conn, roll.id) if roll.campaign_id is not None else None
            if j is None or j.kind != J.CON or not j.failed or j.undone_how is not None:
                return
            if UNCONSCIOUS_CON not in held(conn, roll.campaign_id, roll.investigator_id):
                return
        name = roll.investigator_name or "?"
        ctx = Ctx(db_path=db_path, owner_id=int(roll.user_id), guild_id=None, lang=lang)
        view = ConsciousView(ctx, f"nb_conscious:b16s:{roll.id}", roll.campaign_id, roll.investigator_id, name)
        hold(view, await interaction.followup.send(render("b16s_con_typed_failed", lang, name=name)
                                                   + "\n" + render("fx12c_conscious_or_luck", lang), view=view,
                                                   wait=True, allowed_mentions=discord.AllowedMentions.none()))
    except Exception:                                   # noqa: BLE001 - the roll and the mark stand
        log.warning("Could not post Stay conscious for a typed CON roll (roll %s)", getattr(roll, "id", None),
                    exc_info=True)


async def after_read(db_path: str, interaction: discord.Interaction, roll, lang: str) -> None:
    """The one follow-up of an ordinary check the bot read as a roll it judges (run_check, judge_dying):
    the CON roll to stay conscious (after_con) and the Sanity loss's INT roll (sanity_day_views.after_int). Called by
    every path that posts such a check: a typed /check (also a party prompt's player press), a Keeper's press on a party
    prompt, a Keeper's talent pick request. Nothing when the roll was not read."""
    if roll.campaign_id is not None and roll.subject_key == "CON" and roll.rules.ruleset == PULP:
        ctx = Ctx(db_path=db_path, owner_id=int(roll.user_id), guild_id=interaction.guild_id, lang=lang)
        await dying_followup(interaction, ctx, roll)
    await after_con(db_path, interaction, roll, lang)
    from apps.discord_bot.sanity_day_views import after_int
    await after_int(db_path, interaction, roll, lang)


async def after_augment(db_path: str, interaction: discord.Interaction, roll, lang: str) -> None:
    """The Sanity an augmented use cost (cocbot.pulp.augment.settle, written with the roll) read as any
    loss is (the day's total, an insanity it brings, sanity_day_views.follow), posted under the roll when there is
    news. Nothing otherwise; a failure here leaves the roll and the loss as they stand."""
    try:
        from cocbot.pulp.augment import san_line
        with get_conn(db_path) as conn:
            ev = san_line(conn, roll)
        if ev is None:
            return
        from apps.discord_bot.sanity_day_views import follow
        lines, view, _ = follow(db_path, interaction.user.id, roll.campaign_id, roll.investigator_id, ev, lang)
        if not lines:
            return
        kw = {"allowed_mentions": discord.AllowedMentions.none()}
        if view is not None:
            kw["view"] = view
        hold(view, await interaction.followup.send("\n".join(lines)[:2000], wait=True, **kw))
    except Exception:                                   # noqa: BLE001 - the roll and the loss stand
        log.warning("Could not post an augmented use's Sanity (roll %s)", getattr(roll, "id", None), exc_info=True)


def damage_allowance(talent_key: str) -> int:
    """How much of one round's damage a talent paid for with Luck takes off (Tough Guy), from its data; 0: none."""
    from cocbot.pulp import data
    t = data.talent((talent_key or "").strip().lower())
    return int(t.effects.get("damage_reduction", 0)) if t is not None else 0


class SoakModal(QuestionModal):
    """Tough Guy: the round's damage and how much of it to take off (0 to the allowance)."""

    def __init__(self, parent: "SoakView"):
        lang = parent.ctx.lang
        super().__init__(title=label("tg_modal_title", lang, 45))
        self.parent = parent
        self.damage = self.add_text(label("tg_field_damage", lang, 45), required=True, max_length=3)
        self.off = self.add_text(label("tg_field_off", lang, 45, max=parent.allowance), required=True, max_length=2,
                                 default=str(parent.allowance))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.submit(interaction, str(self.damage.value), str(self.off.value))


def _soak_suspended(db_path: str, interaction: discord.Interaction):
    """The refusal of taking damage off with a talent (Tough Guy) while the presser's hero has its talents
    suspended (None: allowed, or no hero here: the wound's own reading answers)."""
    from cocbot.pulp import data
    from cocbot.pulp.amnesia import refusal as suspended
    from cocbot.pulp.service import PulpService
    key = next((k for k, t in data.talents().items() if t.effects.get("damage_reduction")), "tough_guy")
    try:
        with get_conn(db_path) as conn:
            hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                  getattr(interaction, "channel_id", None))
            return suspended(conn, hero.inv.id, key)
    except CharacterError:
        return None


def reserve_payment(tx, cid, iid, owner, event, absorbed, hit):
    from cocbot.characters.service import InvalidState
    from cocbot.pulp import tough_guy as TG
    if event is not None and absorbed:
        payment = TG.payment(tx, cid, iid)
        if not payment or payment.event != int(event) or payment.left < absorbed:
            raise InvalidState(Msg("b15t_receipt_used"))
        TG.record(tx, TG.USE, payment, iid, owner, absorbed, hp_event_id=hit,
                  lines=[(1, hit, absorbed)] if hit is not None else None)


class SoakView(Question, OwnedView):
    """Tough Guy's receipt: "Enter the damage" opens the form; the wound is then applied with the reduced damage
    exactly as /pulp wound applies it. Once."""

    def __init__(self, ctx: Ctx, allowance: int, key: str, event_id: Optional[int] = None):
        super().__init__(ctx)
        self.allowance, self.key, self.used = int(allowance), key, False
        self.event_id = event_id            # the spend, so a Keeper's Apply that took it off is seen
        self.message = None
        self.soak_button = discord.ui.Button(label=label("tg_btn_damage", ctx.lang, 80), emoji="🛡️",
                                             style=discord.ButtonStyle.primary)
        self.soak_button.callback = self._open  # type: ignore[assignment]
        self.add_item(self.soak_button)
        from cocbot.pulp.service import PulpService
        with get_conn(ctx.db_path) as conn:
            hero = PulpService(conn).acting_hero(ctx.owner_id, ctx.guild_id, ctx.channel_id)
        self.ask(ctx.db_path, "receipt", "opener", user=ctx.owner_id, investigator=hero.inv.id,
                 campaign=hero.ctx.campaign.id if hero.ctx else None, channel=ctx.channel_id,
                 amounts={"hp": hero.inv.hp}, data=dict(allowance=allowance, key=key, event_id=event_id,
                                                          guild=ctx.guild_id))

    async def _open(self, interaction: discord.Interaction) -> None:
        if self.used:
            await _say(interaction, f"⚠️ {render('nb_used', self.ctx.lang)}")
            return
        self.message = getattr(interaction, "message", None)
        if self.event_id is not None:   # what is left of the payment (the hit's post may draw on it)
            left = self._left(interaction)
            if left is not None and left <= 0:
                await _say(interaction, f"⚠️ {render('b15t_receipt_used', self.ctx.lang)}")
                return
            if left is not None:
                self.allowance = left
        await interaction.response.send_modal(SoakModal(self))

    def _left(self, interaction) -> Optional[int]:
        """The points left of this receipt's payment (0: used, ended or no longer the newest; None: no
        hero to read)."""
        from cocbot.pulp import tough_guy as TG
        from cocbot.pulp.service import PulpService
        try:
            with get_conn(self.ctx.db_path) as conn:
                hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                      getattr(interaction, "channel_id", None))
                p = TG.payment(conn, hero.ctx.campaign.id if hero.ctx is not None else None, hero.inv.id)
        except CharacterError:
            return None
        return p.left if p is not None and p.event == int(self.event_id) else 0

    async def submit(self, interaction: discord.Interaction, damage_text: str, off_text: str) -> None:
        from apps.discord_bot.pulp_cog import apply_wound
        from cocbot.pulp.service import PulpService
        from cocbot.ui.pulp_text import needs_pulp_text
        lang = self.ctx.lang
        damage, off = damage_text.strip(), off_text.strip()
        if not (damage.isdigit() and int(damage) <= 999 and off.isdigit() and int(off) <= self.allowance):
            await _say(interaction, f"⚠️ {render('tg_invalid', lang, max=self.allowance)}")
            return
        if self.used:
            await _say(interaction, f"⚠️ {render('nb_used', lang)}")
            return
        damage, off = int(damage), int(off)
        why = _soak_suspended(self.ctx.db_path, interaction)
        if why is not None and off:
            await _say(interaction, f"⚠️ {localize(why, lang)}")
            return
        ctx = ctx_for(self.ctx.db_path, interaction, lang)
        try:
            with get_conn(self.ctx.db_path) as conn:
                hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                      getattr(interaction, "channel_id", None))
            camp = hero.ctx.campaign.name if hero.ctx is not None else None
            if hero.rules.ruleset != PULP:
                await _say(interaction, needs_pulp_text(hero.inv, camp, lang))
                return
            PulpService.hit_points(hero.inv)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        from cocbot.campaigns.hits import plan
        cid = hero.ctx.campaign.id if hero.ctx else None
        try:
            with get_conn(ctx.db_path) as conn:
                preview = plan(conn, cid, hero.inv, "receipt", damage, tough=off)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        absorbed = damage - preview.damage

        def reserve(tx, hit):
            reserve_payment(tx, cid, hero.inv.id, self.ctx.owner_id, self.event_id, absorbed, hit)

        note = render("tg_note", lang, name=hero.inv.name, damage=damage, off=absorbed, taken=preview.damage)
        self.used = True
        if preview.question == "resist":
            from apps.discord_bot.pulp_failures import wound_choice
            try:
                with self.answering(interaction, (damage, off)):
                    view = wound_choice(ctx.db_path, lang, hero, damage, interaction, reserve=reserve, lead=note, off=off,
                                        payment=self.event_id, absorbed=absorbed)
            except CharacterError as exc:
                self.used = False
                await reply_error(interaction, exc, ctx)
                return
            await interaction.response.send_message(view.prompt(preview.damage), view=view, ephemeral=hero.ctx is None)
            return
        if not await apply_wound(ctx.db_path, interaction, ctx, hero, damage, note=note, reserve=reserve, off=off, question=self):
            self.used = False
            return
        self.soak_button.disabled = True
        self.stop()
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                log.warning("Could not disable Enter the damage")


_wound_posts = WeakValueDictionary()


async def cancel_replaced_con(db_path, hits):
    """A Tough Guy replacement has its own CON offer if still due."""
    for hit in hits or ():
        view = _wound_posts.get((db_path, hit.event))
        host = shown_view(view) if view else None
        if not host or host.is_finished() or not host.message or view.con_button not in host.children or not view._gone():
            continue
        view.con_button.disabled = True
        view.con_button.label = label("tr1_no_con", view.ctx.lang, 80)
        try:
            if host is view:
                await host.message.edit(content=render("tr1_wound_replaced", view.ctx.lang, name=view._name()),
                                        view=host, allowed_mentions=discord.AllowedMentions.none())
            else:
                await host.message.edit(view=host)
        except discord.HTTPException:
            log.warning("Could not disable Roll CON for replaced hit %s", hit.event)


class WoundNextView(_OnceView):
    """After an applied /pulp wound that calls for a CON roll: "Roll CON". Staying conscious with
    Luck answers a failed roll (p. 61), so it is offered on the failure's post (ConsciousView), not before the roll."""

    def __init__(self, ctx: Ctx, key: str, about: Optional[tuple] = None, hit: Optional[tuple] = None):
        super().__init__(ctx, about)
        self.key = key
        self.hit = hit
        self.keeper_campaign = hit[0] if hit is not None else None
        self.con_button = self.button("nb_btn_con", "🎲", self._con)
        if hit:
            _wound_posts[ctx.db_path, hit[2]] = self
        self.ask(ctx.db_path, "con.wound", "either", user=ctx.owner_id, channel=ctx.channel_id,
                 campaign=self.keeper_campaign, investigator=about[0] if about else None, event=hit[2] if hit else None,
                 data=dict(key=key, about=about, hit=hit))

    def precheck(self) -> Optional[str]:
        return self._gone()

    def validate_press(self, conn, question):
        from cocbot.characters.service import InvalidState
        why = self._still(conn)
        if why:
            raise InvalidState(why)

    def _gone(self) -> Optional[str]:
        """Why the hit's CON roll no longer applies (None: it does): also once the hero is at 0 or marked
        Unconscious, Dying or Dead (a later hit took them there). On the personal sheet, at 0 hit points."""
        with get_conn(self.ctx.db_path) as conn:
            why = self._still(conn)
        return None if why is None else localize(why, self.ctx.lang)

    def _name(self) -> str:
        return self.about[1] if self.about else "?"

    def _still(self, conn):
        """The same reason, read again at Confirm inside the Luck spend's transaction (a Msg: refused)."""
        if self.hit is None:
            return conscious_gone_in(conn, None, self.about[0] if self.about else None, self._name())
        cid, iid, ev = self.hit
        why = reason_gone_in(conn, cid, iid, self._name(), ev, up=True, switch=True)
        if why is None:
            from cocbot.pulp.states import con_owed     # a typed CON check may have made this roll
            if con_owed(conn, cid, iid) != int(ev):
                # Only attribute it to healing if the gain came before another hit, roll or new day.
                from cocbot.campaigns.sanity_day import GAME_DAY
                from cocbot.pulp import judged
                change = conn.execute(
                    "SELECT kind='resource' AND CAST(new_value AS INTEGER)>CAST(old_value AS INTEGER) "
                    "AND reverted_by_event_id IS NULL FROM campaign_events WHERE campaign_id=? AND event_id>? "
                    "AND (kind=? OR (investigator_id=? AND (field='hp' OR (kind=? AND field=?)))) "
                    "ORDER BY event_id LIMIT 1", (cid, ev, GAME_DAY, iid, judged.JUDGED, judged.CON)).fetchone()
                if change and change[0]:
                    return Msg("con_wound_treated", name=self._name())
                return Msg("b16s_con_rolled", name=self._name())
        return why

    async def _con(self, interaction: discord.Interaction) -> bool:
        why = self._gone()
        if why is not None:
            await _say(interaction, f"⚠️ {why}")
            return False
        box: dict = {}

        def judge(svc, roll) -> None:
            if self.hit is None:
                return
            from cocbot.pulp import judged
            from cocbot.pulp.states import con_failed
            cid, iid, ev = self.hit
            from cocbot.pulp.states_std import con_failed as major_failure
            standard = svc.channel_rules(cid)[1].ruleset != PULP
            box["standard"] = standard
            fail = major_failure if standard else con_failed
            box["changes"] = judged.judge(
                svc, roll, judged.MAJOR_CON if standard else judged.CON, cid, iid,
                lambda: fail(svc, cid, iid, interaction.user.id, ev))
        roll = await con_roll_for(self, interaction, self.hit[0] if self.hit else None,
                                  self.hit[1] if self.hit else None, judge)
        if roll is None:
            return False
        if box.get("standard"):
            await post_followup(interaction, render("con1c_rules", self.ctx.lang,
                                                   rules=render("pp_ruleset_coc7e", self.ctx.lang)))
        if self.hit is not None and not outcome(roll).regular_passed:
            from cocbot.ui.pulp_text import state_lines
            text = state_lines(box.get("changes") or (), self.ctx.lang).lstrip("\n")
            if text:                                    # the two Luck answers are either/or
                text += "\n" + render("fx12c_conscious_or_luck", self.ctx.lang)
                await post_followup(interaction, text, self.after_failure())
        return True

    def after_failure(self):
        """The failed roll's post carries Stay conscious (Luck) for round 1."""
        cid, iid = (self.hit[0], self.hit[1]) if self.hit is not None else (None, self.about[0] if self.about else None)
        return ConsciousView(self.ctx, f"nb_conscious:{self.key}", cid, iid, self._name())


class ConsciousView(_OnceView):
    """(p. 61): after a failed CON roll to stay conscious, or being knocked out, "Stay conscious (Luck)"
    for that player: the /pulp conscious action for round 1, keyed so it is charged once. In a campaign it lifts the
    Unconscious mark (cocbot.pulp.conscious); the receipt offers the next round and Falls unconscious."""

    def __init__(self, ctx: Ctx, key: str, campaign_id: Optional[int], investigator_id: Optional[int], name: str):
        super().__init__(ctx, (investigator_id, name) if investigator_id is not None else None)
        self.key, self.campaign_id, self.investigator_id, self.name = key, campaign_id, investigator_id, name
        self.conscious_button = self.button("nb_btn_conscious", "💪", self._conscious)
        mark = None
        if campaign_id and investigator_id:
            from cocbot.pulp.states import held, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO
            with get_conn(ctx.db_path) as conn:
                marks = held(conn, campaign_id, investigator_id)
                mark = marks.get(UNCONSCIOUS_CON) or marks.get(UNCONSCIOUS_ZERO)
        self.ask(ctx.db_path, "conscious", "opener", user=ctx.owner_id, campaign=campaign_id,
                 condition=mark.condition_id if mark else None,
                 investigator=investigator_id, channel=ctx.channel_id, data=dict(key=key, name=name))

    psychic_payment = None
    psychic_mark = None

    def _still(self, conn):
        if self.psychic_payment is not None:
            from cocbot.pulp.psychic import stored
            if stored(conn, self.psychic_payment.roll_id) != self.psychic_payment:
                return Msg("sw_w_conscious_awake", name=self.name)
            if self.campaign_id is not None:
                from cocbot.pulp.states import UNCONSCIOUS_CON, held
                mark = held(conn, self.campaign_id, self.investigator_id).get(UNCONSCIOUS_CON)
                if mark is None or mark != self.psychic_mark:
                    return Msg("fx18z_old_wound")
        return conscious_gone_in(conn, self.campaign_id, self.investigator_id, self.name)

    def precheck(self) -> Optional[str]:
        with get_conn(self.ctx.db_path) as conn:
            why = self._still(conn)
        return None if why is None else localize(why, self.ctx.lang)

    async def _conscious(self, interaction: discord.Interaction) -> bool:
        from apps.discord_bot.pulp_views import start_spend
        # used up only once confirmed: Cancel leaves the button live
        await start_spend(interaction, ctx_for(self.ctx.db_path, interaction, self.ctx.lang), "stay_conscious",
                          round_number=1, request_key=self.key,
                          then=self.close_on(getattr(interaction, "message", None)), still=self._still,
                          source=dict(parent=self.question_id))
        return False


def reason_gone(db_path: str, campaign_id: int, investigator_id: int, name: str, hit: Optional[int] = None,
                want: tuple = (), up: bool = False) -> Optional[str]:
    """Why a state's button no longer applies, read now (None: it still does): the hero left the campaign,
    the campaign is no longer Pulp, the hit it belongs to was reverted, (want: the states one of which must be
    held) the hero no longer holds them, or (up: a hit's CON roll above 0) the hero is at 0 or marked Dying or Dead.
    A Msg: the caller renders it in the reader's language."""
    with get_conn(db_path) as conn:
        return reason_gone_in(conn, campaign_id, investigator_id, name, hit, want, up)


def reason_gone_in(conn, campaign_id: int, investigator_id: int, name: str, hit: Optional[int] = None,
                   want: tuple = (), up: bool = False, switch=False):
    """reason_gone on an open connection (Confirm reads it inside the Luck spend's transaction)."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp.states import DEAD, DYING, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO, held
    svc = CampaignService(conn)
    p = svc._participant(campaign_id, investigator_id)
    if p is None or p.status != "active":
        return Msg("rs3_left", name=name)
    if not switch and svc.channel_rules(campaign_id)[1].ruleset != PULP:
        return Msg("s1_not_pulp", name=name)
    if hit is not None:
        r = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE event_id=?", (int(hit),)).fetchone()
        if r is None or r[0] is not None:
            return Msg("s1_hit_reverted", name=name)
    h = held(conn, campaign_id, investigator_id) if (want or up) else {}
    if up and ((p.hp is not None and int(p.hp) <= 0) or {DYING, DEAD, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON} & set(h)):
        return Msg("fx_x_wound_gone", name=name)        # Unconscious too
    if want and not any(k in h for k in want):
        if DYING in want and DEAD not in want and DEAD in h:
            return Msg("s1_dead_now", name=name)
        return Msg("s1_not_dying" if want == (DYING,) else "s1_avoid_gone", name=name)
    return None


def conscious_gone_in(conn, campaign_id: Optional[int], investigator_id: Optional[int], name: str):
    """Why a Stay conscious (Luck) button no longer applies for the hero now (a Msg; None: it does), read at the press
    and again at Confirm. (p. 61): the spend answers a failed CON roll or being knocked out, so in a
    campaign it applies while the hero holds an Unconscious mark or is kept awake by an earlier round
    (cocbot.pulp.conscious), and not once they left the campaign or are marked Dead. On the personal sheet the bot
    holds no marks: it always applies."""
    from cocbot.campaigns.service import CampaignService
    if investigator_id is None or campaign_id is None:
        return None
    p = CampaignService(conn)._participant(campaign_id, investigator_id)
    if p is None or p.status != "active":
        return Msg("rs3_left", name=name)
    from cocbot.pulp.conscious import why_not
    why = why_not(conn, campaign_id, investigator_id)
    return None if why is None else Msg(f"sw_w_conscious_{why}", name=name)


async def drop_stale(interaction, view):
    """Remove an unfit mark only if it is still the one the question named."""
    from cocbot.pulp.states import drop_unfit, unfit, unfit_line
    from cocbot.campaigns.service import CampaignService
    cid, iid, lang = view.campaign_id, view.investigator_id, view.ctx.lang
    with get_conn(view.ctx.db_path) as conn:
        if not unfit(CampaignService(conn), cid, iid)[0]:
            return False
    try:
        with view.answering(interaction, "remove") as tx:
            keys, hp, name = drop_unfit(CampaignService(tx), cid, iid, interaction.user.id)
    except CharacterError as exc:
        await reply_error(interaction, exc, view.ctx)
        return True
    if not keys:
        return True
    text = unfit_line(name, hp, keys, lang)
    try:
        await announcer.post(interaction, text)
    except discord.HTTPException:
        log.warning("Could not post a removed mark")
    return True


def write_states(db_path: str, fn):
    """One state writer (cocbot.pulp.states) in its own transaction; returns its changes."""
    from cocbot.campaigns.service import CampaignService
    with get_conn(db_path) as conn:
        if conn.in_transaction:
            conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            out = fn(CampaignService(conn))
        except Exception:
            conn.rollback()
            raise
        conn.commit()
    return out


async def post_followup(interaction: discord.Interaction, text: str, view=None) -> None:
    """A public line after a button's own answer (its view held, so its buttons go when it times out)."""
    extra = {"view": view} if view is not None else {}
    try:
        await announcer.post(interaction, text, view)
    except discord.HTTPException:
        log.warning("Could not post a state line")


async def dying_followup(interaction, ctx, roll):
    """Read the stored Pulp judgment, whether the player typed CON or used a button."""
    from cocbot.pulp.states import DEAD, DYING, dying_roll_outcome, held
    with get_conn(ctx.db_path) as conn:
        outcome = dying_roll_outcome(conn, roll.id)
        mark = held(conn, roll.campaign_id, roll.investigator_id).get(DEAD if outcome == "died" else DYING)
    if outcome not in ("held", "died") or mark is None:
        return
    name = roll.investigator_name or "?"
    dead = outcome == "died"
    nxt = DyingView(ctx, roll.campaign_id, roll.investigator_id, name, f"dying:{roll.id}",
                    hit=mark.source, dead=dead, mark=mark)
    text = render("s1_dies" if dead else "s1_holds", ctx.lang, name=name)
    if dead:
        text += "\n" + render("sw_w_blaze", ctx.lang)
    await post_followup(interaction, text, nxt if nxt.children else None)


class DyingView(_OnceView):
    """On the post for a dying hero, for that player: "Roll CON (dying)" (an ordinary CON check: a
    success holds on for the round and posts the button again, a failure marks Dead in place of Dying) and "Avoid
    death (all Luck)" (the /pulp cheat_death action, offered when the hero has the Luck for it and the campaign
    allows it)."""

    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str, key: str,
                 hit: Optional[int] = None, dead: bool = False, mark=None):
        super().__init__(ctx, (investigator_id, name))
        self.campaign_id, self.investigator_id, self.name, self.key = campaign_id, investigator_id, name, key
        from cocbot.pulp.states import held, DEAD, DYING
        with get_conn(ctx.db_path) as conn:
            self.mark = mark or held(conn, campaign_id, investigator_id).get(DEAD if dead else DYING)
        self.hit = hit          # the hit the state came from (a press after it was reverted changes nothing)
        self.keeper_campaign = campaign_id      # a Keeper may make the dying roll for the player
        if not dead:            # a dead hero's post carries Avoid death only
            self.con_button = self.button("s1_btn_con_dying", "🩸", self._con)
        if _avoid_offered(ctx.db_path, campaign_id, investigator_id):
            self.avoid_button = self.button("s1_btn_avoid_death", "💀", self._avoid)
        if self.children:
            self.ask(ctx.db_path, "con.dying", "either", user=ctx.owner_id, channel=ctx.channel_id,
                     campaign=campaign_id, investigator=investigator_id,
                     condition=self.mark.condition_id if self.mark else None,
                     data=dict(name=name, key=key, hit=hit, dead=dead))

    def precheck(self) -> Optional[str]:
        if self._standard_now():                # Roll CON follows 7e; Avoid death refuses (_gone)
            return None
        return self._gone(())

    def _standard_now(self) -> bool:
        """The campaign plays standard 7e now (switched from Pulp since this post)."""
        from cocbot.campaigns.service import CampaignService
        with get_conn(self.ctx.db_path) as conn:
            return CampaignService(conn).channel_rules(self.campaign_id)[1].ruleset != PULP

    def _gone(self, want) -> Optional[str]:
        with get_conn(self.ctx.db_path) as conn:
            why = self._still(conn, want)
        return None if why is None else localize(why, self.ctx.lang)

    def _still(self, conn, want):
        from cocbot.pulp.states import held
        why = reason_gone_in(conn, self.campaign_id, self.investigator_id, self.name, self.hit, want)
        if not why and self.mark and self.mark != held(conn, self.campaign_id, self.investigator_id).get(self.mark.key):
            return Msg("fx18z_old_wound")
        return why

    async def _con(self, interaction: discord.Interaction) -> bool:
        from cocbot.pulp.states import DYING
        if self._standard_now():                # the dying roll by the campaign's rules now (7e), as
            from apps.discord_bot.wound_views import std_dying_con      # a plain /check CON is read
            return await std_dying_con(self, interaction)
        why = self._gone((DYING,))
        if why is not None:
            await _say(interaction, f"⚠️ {why}")
            return False
        if await drop_stale(interaction, self):
            return True                                 # Dying no longer fitted; nothing rolled
        roll = await con_roll_for(self, interaction, self.campaign_id, self.investigator_id, dying_roll=True)
        if roll is None:
            return False
        await dying_followup(interaction, self.ctx, roll)
        return True

    async def _avoid(self, interaction: discord.Interaction) -> bool:
        from apps.discord_bot.pulp_views import start_spend
        from cocbot.pulp.states import DEAD, DYING
        if self.by_keeper(interaction):                 # the player's Luck, the player's choice
            await _say(interaction, f"⚠️ {render('sw_w_luck_player_only', self.ctx.lang, name=self.name)}")
            return False
        why = self._gone((DYING, DEAD))
        if why is not None:
            await _say(interaction, f"⚠️ {why}")
            return False
        if await drop_stale(interaction, self):
            return True                                 # the Dying it was for no longer fitted; no Luck
        # used up only once confirmed: Cancel leaves both buttons live; Confirm reads the reason again
        await start_spend(interaction, ctx_for(self.ctx.db_path, interaction, self.ctx.lang), "avoid_death",
                          request_key=f"s1_avoid:{self.key}", then=self.close_on(getattr(interaction, "message", None)),
                          still=lambda conn: self._still(conn, (DYING, DEAD)), source=dict(parent=self.question_id))
        return False


def _avoid_offered(db_path: str, campaign_id: int, investigator_id: int) -> bool:
    from cocbot.campaigns.service import CampaignService
    with get_conn(db_path) as conn:
        svc = CampaignService(conn)
        p = svc._participant(campaign_id, investigator_id)
        return p is not None and R.avoid_death_eligible(p.luck) and svc.channel_rules(campaign_id)[1].pulp_avoid_death


def dying_view(db_path: str, changes, lang: str, key: str) -> Optional["DyingView"]:
    """The buttons for the hero a change has just marked dying (Roll CON (dying), Avoid death) or dead
    (Avoid death, where it is offered) (None: nobody, or nothing to offer)."""
    if any(getattr(x, "std", False) for x in changes or ()):     # a standard 7e campaign's own buttons
        from apps.discord_bot.wound_views import std_view
        return std_view(db_path, changes, lang, key)
    from cocbot.pulp.states import DEAD, DYING, UNCONSCIOUS_ZERO, dead_added, dying_added, held
    c = dying_added(changes or ())
    dead = False
    if c is None:
        c, dead = dead_added(changes or ()), True
    if c is None:               # knocked out at 0 (not dying): Stay conscious (Luck), p. 61
        z = next((x for x in changes or () if x.added and x.key == UNCONSCIOUS_ZERO and x.user_id), None)
        if z is None:
            return None
        zctx = Ctx(db_path=db_path, owner_id=int(z.user_id), guild_id=None, lang=lang)
        return ConsciousView(zctx, f"nb_conscious:{key}", z.campaign_id, z.investigator_id, z.name)
    if not c.user_id:
        return None
    with get_conn(db_path) as conn:
        h = held(conn, c.campaign_id, c.investigator_id).get(DEAD if dead else DYING)
    ctx = Ctx(db_path=db_path, owner_id=int(c.user_id), guild_id=None, lang=lang)
    view = DyingView(ctx, c.campaign_id, c.investigator_id, c.name, key, h.source if h is not None else None, dead)
    return view if view.children else None


def con_view(db_path: str, campaign_id: Optional[int], investigator_id: Optional[int], hit: Optional[int], lang: str,
             key: str) -> Optional["WoundNextView"]:
    """A written hit of at least half the maximum that leaves a Pulp hero above 0 (any writer: /adjust,
    /keeper adjust, the Console, a table's Apply) carries that player's Roll CON and Stay conscious (Luck), as
    /pulp wound's post does. None: the hit calls for no CON roll."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp.states import con_roll_due
    if campaign_id is None or investigator_id is None or hit is None:
        return None
    with get_conn(db_path) as conn:
        svc = CampaignService(conn)
        p = svc._participant(campaign_id, investigator_id)
        if p is None:
            return None
        if svc.channel_rules(campaign_id)[1].ruleset != PULP:
            from apps.discord_bot.wound_views import pending_view
            return pending_view(db_path, campaign_id, investigator_id, hit, lang)
        if con_roll_due(conn, campaign_id, investigator_id) != hit:
            return None
        inv = svc._view(p)
    ctx = Ctx(db_path=db_path, owner_id=int(p.user_id), guild_id=None, lang=lang)
    return WoundNextView(ctx, key, (inv.id, inv.name), (campaign_id, investigator_id, int(hit)))


class SanityRollView(_OnceView):
    """After Avoiding Certain Death, "Roll Sanity" for that player (an ordinary SAN check)."""

    def __init__(self, ctx: Ctx, about: Optional[tuple] = None):
        super().__init__(ctx, about)
        self.san_button = self.button("nb_btn_san", "🧠", self._san)
        self.ask(ctx.db_path, "san.roll", "opener", user=ctx.owner_id, channel=ctx.channel_id, data=dict(about=about))

    async def _san(self, interaction: discord.Interaction) -> bool:
        return await post_check_roll(interaction, self.ctx.db_path, "SAN", self.ctx.lang,
                                     question=self, near_death=True) is not None


def _undone_code(kind: str) -> str:
    from cocbot.pulp.judged import PSYCHIC
    return "b14l_undone_psychic" if kind == PSYCHIC else f"sw_w_undone_{kind}"


def undone_text(u, lang: str) -> str:
    """The public line for a judged failure undone (cocbot.pulp.judged.Undone)."""
    text = render(_undone_code(u.kind), lang, name=u.name, how=render(f"sw_w_how_{u.how}", lang))
    if u.partial:
        text += "\n" + render("sw_w_undo_partial", lang, name=u.name)
    return text


async def post_undone(interaction: discord.Interaction, db_path: str, u, lang: str, private: bool = False) -> None:
    """A judged failure undone, said in public (privately for a private roll), with the buttons the state
    it puts back calls for: Roll CON (dying) for a dying hero, Roll CON (hourly) for a stabilised 7e investigator."""
    if u is None:
        return
    from cocbot.pulp import judged as J
    from cocbot.pulp.states import DYING, STABILISED, held
    with get_conn(db_path) as conn:
        h = held(conn, u.campaign_id, u.investigator_id)
        from cocbot.campaigns.service import CampaignService
        pulp = CampaignService(conn).channel_rules(u.campaign_id)[1].ruleset == PULP
    ctx = Ctx(db_path=db_path, owner_id=int(u.user_id), guild_id=None, lang=lang)
    key, view = f"sw_w:{u.roll_id}", None
    if u.kind == J.DYING and DYING in h:
        if pulp:
            view = DyingView(ctx, u.campaign_id, u.investigator_id, u.name, key, h[DYING].source)
        else:
            from apps.discord_bot.wound_views import StdDyingView
            view = StdDyingView(ctx, u.campaign_id, u.investigator_id, u.name, key)
    elif u.kind == J.HOURLY and STABILISED in h:
        from apps.discord_bot.wound_views import StabilisedView
        view = StabilisedView(ctx, u.campaign_id, u.investigator_id, u.name, key)
    extra = {"view": view} if view is not None and view.children else {}
    try:
        if private:
            sent = await interaction.followup.send(undone_text(u, lang)[:2000], ephemeral=True,
                                                   allowed_mentions=discord.AllowedMentions.none(), **extra)
            hold(extra.get("view"), sent)
        else:
            await announcer.post(interaction, undone_text(u, lang), extra.get("view"))
    except discord.HTTPException:
        log.warning("Could not post an undone judgement (roll %s)", u.roll_id)


async def tell_luck_unseen(interaction: discord.Interaction, roll, who: str, lang: str, view=None) -> None:
    """The public roll message could not be edited after Luck changed the roll: a short correction in the channel;
    when that fails too, the player is told the table did not get it."""
    from cocbot.rolls.combined import shown_numbers, title
    result = outcome(roll)
    code = "luck_extreme_correction" if not result.waiting and result.level.name == "EXTREME" else "nb_luck_correction"
    text = render(code, lang, who=who, id=roll.id,
                  subject=title(roll) if roll.combined else roll.subject_label,
                  natural=shown_numbers(roll, True), effective=shown_numbers(roll),
                  level=render("fx17b2_pending" if result.waiting else f"lvl_{result.level.name}", lang))
    # A text correction has no roll footer. Leave a hint for a later restart
    # on plain buttons, preserving the ids of persisted questions.
    if view:
        for item in view.children:
            if (isinstance(item, discord.ui.Button) and item.custom_id and not item.is_persistent()
                    and not getattr(item, "question", None)):
                item.custom_id = f"roll:{roll.id}:{item.custom_id}"
    try:
        await announcer.post(interaction, text, view)
        return
    except discord.HTTPException:
        log.warning("Could not post the Luck correction for roll %s", roll.id)
    try:
        await interaction.followup.send(f"{render('nb_luck_correction_failed', lang)}", ephemeral=True)
    except discord.HTTPException:
        log.warning("Could not tell the player the Luck correction was not posted")


# --- Psychoanalysis (cocbot.pulp.psychoanalysis; docs/PULP.md "Psychoanalysis") -----------------------------

def offer_treat(conn, roll) -> bool:
    from cocbot.pulp.psychoanalysis import offer_treat as offer
    return offer(conn, roll)


def offer_psy_fumble(conn, roll) -> bool:
    from cocbot.pulp.psychoanalysis import offer_fumble as offer
    return offer(conn, roll)


def _patient_options(conn, roll, people, lang: str):
    """One option per patient: SAN now of the maximum, marked when temporarily insane or no longer treatable by the
    roller."""
    from cocbot.campaigns.service import resource_max, resource_value
    from cocbot.pulp.psychoanalysis import barred
    out = []
    for i in people[:25]:
        temp = conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND "
                            "bot_key='temporary' AND removed_at IS NULL", (int(roll.campaign_id), i.id)).fetchone()
        code = ("am_psy_option_barred" if barred(conn, roll.campaign_id, roll.investigator_id, i.id)
                else "am_psy_option_temp" if temp else "am_psy_option")
        out.append(discord.SelectOption(label=render(code, lang, name=i.name, san=resource_value(i, "san"),
                                                     max=resource_max(i, "san"))[:100], value=str(i.id)))
    return out


async def treat_recorded(parent, interaction, lang, patient_id):
    """Luck made the recorded course a success. Its patient is already fixed."""
    from apps.discord_bot.pulp_views import rng
    from cocbot.pulp import psychoanalysis as PA
    from cocbot.pulp.one_tx import one_tx
    try:
        with parent.treat_button.question.answering(interaction, patient_id) as conn:
            done = PA.treat(conn, interaction.user.id, interaction.channel_id, parent.roll_id, patient_id, rng())
    except CharacterError as exc:
        await reply_error(interaction, exc, ctx_for(parent.db_path, interaction, lang))
        return
    await announcer.post(interaction, treat_text(done, lang, parent.db_path))
    await _redraw_roll(parent, interaction.message)


async def press_treat(parent, interaction: discord.Interaction, lang: str) -> None:
    """The roller picks whom the Psychoanalysis success treats (privately); the treatment is posted in the channel."""
    from cocbot.pulp.psychoanalysis import patients, treat_done
    from cocbot.rolls.service import RollService
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
    why = _same_hero(parent.db_path, interaction, roll)
    if why is not None:
        await _say(interaction, f"⚠️ {render(why, lang)}")
        return
    with get_conn(parent.db_path) as conn:
        done = treat_done(conn, roll.id)
        people = [] if done else patients(conn, roll)
        options = _patient_options(conn, roll, people, lang) if people else []
    if done or not people:
        await _say(interaction, f"⚠️ {render('am_psy_done' if done else 'am_psy_nobody', lang)}")
        return
    await interaction.response.send_message(render("am_psy_pick", lang), ephemeral=True,
                                            view=PatientPickView(parent, roll, options, lang, "treat",
                                                                 getattr(interaction, "message", None)))


async def press_psy_fumble(parent, interaction: discord.Interaction, lang: str, *, failed=False) -> None:
    """A Keeper names the patient of a failed or fumbled course of therapy."""
    from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
    from cocbot.pulp.psychoanalysis import fumble_done, offer_failure, patients
    from cocbot.rolls.service import RollService
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
        keeper = roll is not None and CampaignService(conn).role_of(roll.campaign_id, interaction.user.id) in KEEPER_ROLES
        done = not offer_failure(conn, roll) if failed else roll is not None and fumble_done(conn, roll.id)
        people = patients(conn, roll) if keeper and not done else []
        options = _patient_options(conn, roll, people, lang) if people else []
    if not keeper:
        await _say(interaction, f"⚠️ {render('nt_keeper_only', lang)}")
        return
    if done or not people:
        code = "fx17w_therapy_changed" if failed else "am_psy_done" if done else "am_psy_nobody"
        await _say(interaction, f"⚠️ {render(code, lang)}")
        return
    code = "fx17w_patient" if failed else "am_psy_fumble_pick"
    await interaction.response.send_message(render(code, lang, healer=roll.investigator_name or "?"),
                                            ephemeral=True,
                                            view=PatientPickView(parent, roll, options, lang, "failure" if failed else "fumble",
                                                                 getattr(interaction, "message", None),
                                                                 owner=interaction.user.id))


def treat_text(t, lang: str, db_path: str = "") -> str:
    """The Treat post: who treated whom, the 1D3, SAN old -> new, the halved insanity; in a standard 7e campaign the
    month's therapy and what a success can do in play (words only)."""
    from cocbot.rulesets import PULP as _PULP
    from cocbot.ui.quick_adjust_text import result_text
    name = t.result.investigator.name
    lines = [render("am_psy_treated", lang, healer=t.healer, name=name, roll=t.roll), result_text(t.result, lang)]
    if db_path and t.result.campaign:
        from cocbot.campaigns.sanity_day import INDEFINITE
        from cocbot.campaigns.service import CampaignService
        with get_conn(db_path) as conn:
            marks = CampaignService(conn).conditions(t.result.campaign.id, t.result.investigator.id)
        if any(m.bot_key == INDEFINITE for m in marks):
            lines.append(render("tr2_psy_mark", lang, name=name))
    if t.halved is not None and t.halved.old is None:
        lines.append(render("fx18f2_halve", lang, name=name))
    elif t.halved is not None:
        lines.append(render("am_psy_halved", lang, name=name, old=t.halved.old, new=t.halved.new))
    if t.ruleset != _PULP:
        from cocbot.pulp.psychoanalysis import MONTH_DAYS, days_kept
        kept = False
        if db_path:                             # counted where the campaign keeps game days
            with get_conn(db_path) as conn:
                kept = days_kept(conn, t.result.campaign.id)
        lines += [render("b16s_psy_month_counted", lang, days=MONTH_DAYS) if kept else render("am_psy_std_month", lang),
                  render("am_psy_std_play", lang)]
    return "\n".join(filter(None, lines))


class PatientPickView(Question, OwnedView):
    """The patient of a Psychoanalysis roll, picked once: "treat" (the roller) or "fumble" (a Keeper)."""

    def __init__(self, parent, roll, options, lang: str, what: str, roll_message=None, owner=None):
        super().__init__(Ctx(db_path=parent.db_path, owner_id=int(owner if owner is not None else roll.user_id),
                             guild_id=roll.guild_id, lang=lang, channel_id=roll.channel_id))
        self.parent, self.roll_id, self.lang, self.what, self.roll_message = parent, roll.id, lang, what, roll_message
        self.db_path = parent.db_path
        self.campaign_id = roll.campaign_id
        self.used = False
        self.select = discord.ui.Select(placeholder=label("am_psy_pick_short", lang, 100), options=options, row=0)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        self.details = dict(what=what, options=[[o.label, o.value] for o in options], owner=self.ctx.owner_id)
        self.ask(parent.db_path, "therapy", "opener", user=self.ctx.owner_id, amounts=("san",), campaign=roll.campaign_id,
                 roll=roll.id, data=self.details)

    async def _picked(self, interaction: discord.Interaction) -> None:
        if self.used:
            await _say(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return
        values = getattr(self.select, "values", None) or []
        if not values:
            return
        self.used = True
        await self._do(interaction, int(values[0]))

    async def _do(self, interaction: discord.Interaction, patient_id: int, anyway: Optional[int] = None,
                  question=None, over=False, month=None) -> None:
        from apps.discord_bot.pulp_views import rng
        from cocbot.pulp import psychoanalysis as PA
        from cocbot.pulp.one_tx import one_tx
        from cocbot.campaigns.sanity_day import assess
        try:
            with (question or month or self).answering(interaction, (patient_id, over), selected=patient_id) as conn:
                if self.what == "failure":
                    done = PA.record_failure(conn, interaction.user.id, self.roll_id, patient_id, anyway)
                    counted = PA.days_kept(conn, self.campaign_id)
                elif self.what == "treat":
                    done = PA.treat(conn, interaction.user.id, getattr(interaction, "channel_id", None),
                                    self.roll_id, patient_id, rng(), anyway=anyway)
                else:
                    answer = (question.bout_event, over) if question else None
                    done = PA.apply_fumble(conn, interaction.user.id, self.roll_id, patient_id, rng(), answer=answer,
                                           anyway=anyway)
                    assessed = assess(conn, interaction.user.id, self.campaign_id, patient_id,
                                      done.result.san_event if done.result else None, self.lang)
        except PA.BoutPending as e:
            from apps.discord_bot.sanity_loss_views import BoutQuestionView

            async def settle(press, prompt, ended):
                await self._do(press, patient_id, anyway=anyway, question=prompt, over=ended)

            self.bout_data = dict(therapy=self.details, patient=patient_id, anyway=anyway)
            prompt = BoutQuestionView(self, self.campaign_id, e.event, e.name, answer=settle)
            await prompt.present(interaction, localize(e.args[0], self.lang), edit=True)
            return
        except PA.TreatAgain as e:          # treated less than a game month ago: asked first
            await interaction.response.edit_message(content=localize(e.args[0], self.lang),
                                                    view=_TreatAgainView(self, patient_id, e.event))
            return
        except CharacterError as e:
            self.used = False
            await reply_error(interaction, e, ctx_for(self.parent.db_path, interaction, self.lang))
            return
        self.stop()
        view = None
        if self.what == "failure":
            text = render("fx17w_recorded", self.lang, name=done, id=self.roll_id)
            if not counted:
                text += "\n" + render("am_psy_std_month", self.lang)
        elif self.what == "treat":
            text = treat_text(done, self.lang, self.parent.db_path)
        elif done.result is None:
            text = render("fx17c2_therapy_still", self.lang, healer=done.healer, name=question.name)
        else:
            from apps.discord_bot.sanity_day_views import follow, with_lines
            from cocbot.ui.quick_adjust_text import result_text
            res = done.result
            extra, view, news = follow(self.parent.db_path, interaction.user.id, self.campaign_id, res.investigator.id,
                                       res.san_event, self.lang, assessed=assessed)
            text = "\n".join([render("am_psy_fumbled", self.lang, healer=done.healer, name=res.investigator.name,
                                     roll=done.roll),
                              with_lines(result_text(res, self.lang, insanity_line=news is None), extra, res.reason)])
        if question:
            await question._close(interaction, "fx14l_bout_over_closed" if over else "fx13z_bout_still_closed")
            if over:
                text = render("fx13z_bout_over_said", self.lang, name=question.name) + "\n" + text
        else:
            await interaction.response.edit_message(content=render("pp_posted", self.lang), view=None)
        from apps.discord_bot.sanity_day_views import send_parts
        try:
            await announcer.post(interaction, text, view)
        except discord.HTTPException:
            log.warning("Could not post the Psychoanalysis result of roll %s", self.roll_id)
            await interaction.followup.send(f"{render('pp_post_failed', self.lang)}\n{text}"[:2000], ephemeral=True)
        await _redraw_roll(self.parent, self.roll_message)


class _TreatAgainView(Question, OwnedView):
    """"Treat anyway" or Cancel, for the roller, after a patient treated less than a game month ago."""

    def __init__(self, pick: "PatientPickView", patient_id: int, event: int):
        super().__init__(pick.ctx)
        self.event = event
        self.pick, self.patient_id = pick, int(patient_id)
        self.go = discord.ui.Button(label=label("b16s_btn_treat_anyway", pick.lang, 80), emoji="🛋️",
                                    style=discord.ButtonStyle.primary)
        self.go.callback = self._go  # type: ignore[assignment]
        self.cancel = discord.ui.Button(label=label("kp_btn_cancel", pick.lang, 80))
        self.cancel.callback = self._cancel  # type: ignore[assignment]
        self.add_item(self.go)
        self.add_item(self.cancel)
        self.ask(pick.ctx.db_path, "therapy.month", "opener", amounts=("san",), campaign=pick.campaign_id,
                 investigator=patient_id, user=pick.ctx.owner_id, roll=pick.roll_id, data=dict(**pick.details, event=event))

    async def _go(self, interaction: discord.Interaction) -> None:
        if self.is_finished():
            await _say(interaction, render("nb_used", self.pick.lang))
            return
        self.stop()
        await self.pick._do(interaction, self.patient_id, anyway=self.event, month=self)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        try:
            with self.answering(interaction, "cancel", withdrawn=True):
                pass
        except CharacterError as exc:
            await reply_error(interaction, exc, self.ctx)
            return
        self.stop()
        self.pick.used = False
        await interaction.response.edit_message(content=render("kp_cancelled", self.pick.lang), view=None)


__all__ = ["DyingView", "JoinedView", "PsychicAmountModal", "SanityRollView", "WoundNextView", "con_view", "dying_view", "join_views", "reason_gone", "reason_gone_in", "shown_view", "write_states", "fumble_cost", "offer_fumble", "offer_heal",
           "offer_psychic", "payment_text", "post_check", "press_fumble", "press_heal", "press_psychic",
           "psychic_label", "result_lines", "tell_luck_unseen",
           "PatientPickView", "offer_psy_fumble", "offer_treat", "press_psy_fumble", "press_treat", "treat_text"]
