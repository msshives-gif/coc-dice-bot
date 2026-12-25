"""Where a draft stands in creation: the order of its steps, the step it resumes at and why, and which steps and
ways back its screens offer. Plain values for the creation screens (apps/discord_bot/creation), which draw
them; the rules they rest on stay in the services named below.

* ROW, PULP_ORDER, TITLES: the steps a draft can move between, in order, with the text key of each one's name;
* heading: the steps a screen's "Step 3 of 6" counts;
* next_step: where a draft resumes (CreationService.next_step, and for a Pulp hero the book's order first);
* step_to_draw: the step a screen asked for becomes the one drawn, or a refusal saying why it cannot be;
* resume_at: where /character creation reopens a draft, and the line saying why, before Review's findings;
* age_link: the way back to the Age step a standard 7e screen shows, by what the step did;
* needs_archetype, resume_in_editor, footer_hint: where a draft goes next when it has characteristics to enter.
"""
from __future__ import annotations

from typing import Optional, Tuple

from cocbot.campaigns.creation import talents_bound, talents_in_force
from cocbot.characters import age as age_rules, experience
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.occupations.service import STEPS
from cocbot.pulp import data as pulp_data, rules as pulp_rules
from cocbot.pulp.hero_creation import creation_talents
from engine.errors import InvalidState
from engine.text.i18n import Msg

ROW = ("occupation", "choices", "allocation", "review")          # a standard draft's row of step buttons
PULP_ONLY = ("archetype", "talents")                             # the steps only a Pulp hero has
PULP_ORDER = (*PULP_ONLY, *ROW)                                  # a Pulp hero's steps, as its step menu lists them
TITLES = {"archetype": "pc_nav_archetype", "talents": "pc_nav_talents", "occupation": "nav_occupation",
          "choices": "nav_choices", "allocation": "nav_allocation", "review": "nav_review"}

# The line saying why /character creation opened a step the draft must pass before Review.
WHY = {"archetype": "u5_why_archetype", "talents": "u5_why_talents", "occupation": "u5_why_occupation",
       "age": "ag_why_age"}

# The way back to the Age step, by where the step stands (age_rules.status); any other standing has "other".
AGE_LINK = {age_rules.APPLIED: "ag_nav_applied", age_rules.SKIPPED: "ag_nav_skipped",
            age_rules.PENDING: "ag_nav_pending"}


def heading(conn, inv: Investigator) -> Tuple[str, ...]:
    """The steps a screen's heading counts ("Step 3 of 6"): a Pulp hero's menu; a standard draft's steps from
    the characteristics on, without Age while the campaign the draft is made for has it switched off (also once
    the step was done)."""
    if inv.is_pulp:
        return PULP_ORDER
    age_on = age_rules.campaign_allows(conn, inv)
    return tuple(s for s in STEPS if age_on or s != "age")


def needs_archetype(inv: Investigator) -> bool:
    return inv.is_pulp and (not inv.archetype_key or not inv.core_characteristic or inv.core_pending)


def resume_in_editor(inv: Investigator) -> bool:
    """Creation can open Archetype before rolling, but characteristics themselves need the editor."""
    return bool(inv.missing_characteristics) and not needs_archetype(inv)


def footer_hint(inv: Investigator) -> str:
    """The text key of a screen's footer line saying where the player picks up again: the sheet once the draft
    is finished (an older copy of a screen can stay open), the editor while characteristics are to be entered."""
    if inv.status != STATUS_DRAFT:
        return "screen_resume_edit"
    return "creation_resume_chars" if resume_in_editor(inv) else "creation_resume"


def pulp_next_step(svc, inv: Investigator) -> str:
    """Where a Pulp hero resumes, in the book's order (docs/PULP.md 1.1): archetype, characteristics,
    talents, then the occupation steps as for any investigator."""
    if needs_archetype(inv):
        return "archetype"
    if inv.missing_characteristics:
        return "characteristics"
    arch = pulp_data.archetype(inv.archetype_key)
    errors, _ = pulp_rules.talent_problems(creation_talents(svc.conn, inv.id), arch, talents_in_force(svc.conn, inv),
                                           talents_bound(svc.conn, inv))
    if errors:
        return "talents"
    return svc.next_step(inv)


def next_step(svc, inv: Investigator) -> str:
    """Where a draft resumes (svc: a CreationService): "characteristics" when they are to be entered first."""
    return pulp_next_step(svc, inv) if inv.is_pulp else svc.next_step(inv)


def step_to_draw(svc, inv: Investigator, step: Optional[str]) -> Tuple[str, bool]:
    """(the step to draw, whether the state the screen was asked with still applies) for a draft asked to show
    ``step`` (None: where it resumes). Refuses (InvalidState) a sheet that is not a draft, a step only Pulp has on
    a standard draft, and the characteristics, which are entered on the sheet editor. A step that needs an
    occupation shows the occupation step instead while there is none (Age comes before one), and the other
    step's state means nothing there."""
    if inv.status != STATUS_DRAFT:
        raise InvalidState(Msg("not_draft"))
    if inv.is_pulp:
        if step is None:
            step = pulp_next_step(svc, inv)
        if step == "characteristics":
            raise InvalidState(Msg("pc_chars_next"))
        if step in PULP_ONLY:
            return step, True
    elif step in PULP_ONLY:
        raise InvalidState(Msg("pulp_only"))
    if step is None:
        step = svc.next_step(inv)
    if step == "characteristics":
        raise InvalidState(Msg("enter_chars_first"))
    if svc.occupation_of(inv) is None and step not in ("occupation", "age"):
        return "occupation", False
    return step, True


def recoverable(inv: Investigator, step: str, state: dict) -> bool:
    """A private address is only a hint. Recheck the current ruleset before drawing a detail."""
    if inv.status != STATUS_DRAFT:
        return False
    if not inv.is_pulp and (step in PULP_ONLY or state.get("screen") == "archetype"):
        return False
    return not state.get("preview") or pulp_data.archetype(state["preview"]) is not None


def decision_available(conn, inv: Investigator, step: str) -> bool:
    """Age and package screens also tag navigation. Recheck the decision behind those tags.

    A campaign switch leaves Undo and Drop available. Roll and Finish tag only an actionable button.
    """
    if step == "age":
        status = age_rules.status(conn, inv)
        if status in (age_rules.APPLIED, age_rules.SKIPPED):
            return inv.is_complete
        if status != age_rules.PENDING or not inv.is_complete:
            return False
        band = age_rules.band_for(inv.age)
        return age_rules.hand_typed(inv) or age_rules.room(band, age_rules.before_age(inv).characteristics) >= band.take
    if step == "allocation":
        return bool(inv.experience_package) or experience.campaign_allows(conn, inv)[0]
    return True


def resume_at(svc, inv: Investigator) -> Optional[Tuple[str, Optional[str]]]:
    """Where /character creation reopens a draft, as far as its steps decide: None when the draw decides alone
    (not a draft; characteristics to enter first); (step, text key of the line saying why) for a step the draft
    must pass before Review; (the step it resumes at, None) when Review's findings decide (the screen of the
    first thing that stops Finish, or Review itself)."""
    if inv.status != STATUS_DRAFT:
        return None
    first = next_step(svc, inv)
    if first == "characteristics":
        return None
    return first, WHY.get(first)


def age_link(conn, inv: Investigator, step: str) -> Optional[str]:
    """The text key of the way back to the Age step on a standard 7e draft's screen of ``step``, saying where
    the step stands ("Age: applied"); None on the Age step itself, for a Pulp hero, and when the campaign has
    age modifiers switched off and the draft has no record of the step. An age adjustment already applied or
    skipped keeps its link after the campaign switches them off (the record comes first, age_rules.status),
    while the heading stops counting Age (heading)."""
    if step == "age":
        return None
    s = age_rules.status(conn, inv)
    if s in (age_rules.PULP, age_rules.OFF):
        return None
    return AGE_LINK.get(s, "ag_nav_other")


__all__ = ["AGE_LINK", "PULP_ONLY", "PULP_ORDER", "ROW", "TITLES", "WHY", "age_link", "footer_hint", "heading",
           "decision_available", "needs_archetype", "next_step", "pulp_next_step", "recoverable", "resume_at",
           "resume_in_editor", "step_to_draw"]
