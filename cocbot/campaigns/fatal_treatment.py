"""Which failed treatment calls for the Keeper's ruling on a dying patient, and for whom (docs/PULP.md; Pulp Cthulhu
p. 66). The roll's posts, a ruling asked again and a return to the campaign (rejoin) all read it here."""
from __future__ import annotations

from typing import Optional

from cocbot import event_kinds as ek
from cocbot.event_kinds import FIRST_AID_FATAL as FATAL_EVENT
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.standing import refusal
from cocbot.pulp.roll_actions import heal_roll
from cocbot.pulp.states import DEAD, DYING, STABILISED, held
from cocbot.rolls.combined import as_skill
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService
from cocbot.rulesets import PULP


def first_aid_roll(roll):
    """The roll as the fatal choice reads it: First Aid's own fumble first, else First Aid and the verdict
    agreeing (cocbot.rolls.combined.as_skill)."""
    fumbled = as_skill(roll, ("first_aid",), fumble=True)
    if fumbled is not None and outcome(fumbled).fumble:
        return fumbled
    return as_skill(roll, ("first_aid",))


def fatal_kind(roll) -> Optional[str]:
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


def fatal_result(conn, roll):
    kinds = (FATAL_EVENT, ek.FIRST_AID_DIED, ek.FIRST_AID_SPARED)
    marks = ",".join("?" for _ in kinds)
    return conn.execute(f"SELECT kind, new_value FROM campaign_events WHERE kind IN ({marks}) AND ref_id=? "
                        "AND reverted_by_event_id IS NULL", (*kinds, roll.id)).fetchone()


def fatal_patients(conn, roll, *, ruling=False):
    """One specific wound mark per patient. Standard First Aid leaves a temporary HP until Medicine."""
    svc = CampaignService(conn)
    cid = roll.campaign_id
    here = svc.campaign_for_channel(roll.channel_id, parent_id=roll.thread_parent)
    # Only a ruling on the original wound can outlive the healer's seat.
    # Picking a patient or reissuing the question on rejoin still needs it.
    if (not here or here.id != cid or (not ruling and refusal(conn, cid, roll.investigator_id))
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
    return bool(fatal_kind(roll) and not fatal_result(conn, roll) and fatal_patients(conn, roll))


def fatal_due(conn, roll_id, iid):
    """(roll, kind, (name, mark)) while the Keeper can still rule on this patient for this roll; None: no longer."""
    roll = RollService(conn)._get(roll_id)
    kind = fatal_kind(roll)
    patient = fatal_patients(conn, roll).get(iid) if kind and not fatal_result(conn, roll) else None
    return (roll, kind, patient) if patient else None
