"""Where a draft stands in creation: the order of its steps, the step it resumes at and why, and which steps and
ways back its screens offer. Plain values for the creation screens (apps/discord_bot/creation), which draw
them; the rules they rest on stay in the services named below.

* ROW, PULP_ORDER, TITLES: the steps a draft can move between, in order, with the text key of each one's name;
* heading: the steps a screen's "Step 3 of 6" counts;
* next_step: where a draft resumes (CreationService.next_step, and for a Pulp hero the book's order first);
* step_to_draw: the step a screen asked for becomes the one drawn, or a refusal saying why it cannot be;
* resume_at: where Occupation & skills reopens a draft, and the line saying why, before Review's findings;
* age_link: the way back to the Age step a standard 7e screen shows, by what the step did;
* needs_archetype, draft_control: where a draft goes next when it has characteristics to enter.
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

ROW = STEPS
PULP_ONLY = ("archetype", "talents")
PULP_ORDER = ("archetype", "characteristics", "talents", *ROW[2:])
TITLES = {"characteristics": "u1_step_characteristics", "age": "u1_step_age",
          "archetype": "pc_nav_archetype", "talents": "pc_nav_talents", "occupation": "nav_occupation",
          "choices": "nav_choices", "allocation": "nav_allocation", "review": "nav_review"}

# The line saying why Occupation & skills opened a step the draft must pass before Review.
WHY = {"characteristics": "enter_chars_first",
       "archetype": "u5_why_archetype", "talents": "u5_why_talents", "occupation": "u5_why_occupation",
       "age": "ag_why_age"}

# The way back to the Age step, by where the step stands (age_rules.status); any other standing has "other".
AGE_LINK = {age_rules.APPLIED: "ag_nav_applied", age_rules.SKIPPED: "ag_nav_skipped",
            age_rules.PENDING: "ag_nav_pending", age_rules.UNSET: "ag_nav_missing"}


def heading(conn, inv: Investigator) -> Tuple[str, ...]:
    """The steps a screen's heading counts ("Step 3 of 6"): a Pulp hero's menu; a standard draft's steps from
    the characteristics on, without Age while the campaign the draft is made for has it switched off unless the
    draft already recorded the step."""
    if inv.is_pulp:
        return PULP_ORDER
    return tuple(s for s in ROW if s != "age" or age_link(conn, inv))


def needs_archetype(inv: Investigator) -> bool:
    return inv.is_pulp and (not inv.archetype_key or not inv.core_characteristic or inv.core_pending)


def draft_control(inv: Investigator) -> str:
    """Prerequisite for entering occupation skills directly."""
    if needs_archetype(inv):
        return "pc_btn_archetype"
    if inv.missing_characteristics:
        return "u1_step_characteristics"
    return "editor_creation"


def editor_step(conn, inv):
    from cocbot.occupations.service import CreationService
    if inv.status != STATUS_DRAFT:
        return ""
    step = next_step(CreationService(conn), inv)
    return step if step in ("archetype", "talents", "characteristics") else "creation"


def draft_direction(conn, inv: Investigator) -> Msg:
    key = {"archetype": "pc_btn_archetype", "talents": "pc_btn_talents",
           "characteristics": "u1_step_characteristics"}.get(editor_step(conn, inv), "editor_creation")
    return Msg("draft_button", label=Msg(key))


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
    """Keep a step address separate from the order in which the draft needs work."""
    if step == "characteristics":
        return step, True  # the finished sheet keeps the typing forms
    if inv.status != STATUS_DRAFT:
        raise InvalidState(Msg("not_draft"))
    if step is None:
        step = next_step(svc, inv)
    if step in PULP_ONLY:
        if not inv.is_pulp:
            raise InvalidState(Msg("pulp_only"))
        return step, True
    if step in ("choices", "allocation", "review") and svc.occupation_of(inv) is None:
        return "occupation", False
    return step, True


def switch_notice(inv, step):
    if inv.status == STATUS_DRAFT:
        if step == "age" and inv.is_pulp:
            return "step_now_pulp"
        if step in PULP_ONLY and not inv.is_pulp:
            return "step_now_standard"


def recoverable(inv: Investigator, step: str, state: dict) -> bool:
    """A private address is only a hint. Recheck the current ruleset before drawing a detail."""
    if inv.status != STATUS_DRAFT:
        return step == "characteristics" and not inv.is_archived
    if switch_notice(inv, step):
        return True
    if step == "allocation" and (not inv.occupation_id or draft_control(inv) != "editor_creation"):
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
    """Where Occupation & skills reopens a draft, as far as its steps decide: None when the draw decides alone
    (not a draft); (step, text key of the line saying why) for a step the draft
    must pass before Review; (the step it resumes at, None) when Review's findings decide (the screen of the
    first thing that stops Finish, or Review itself)."""
    if inv.status != STATUS_DRAFT:
        return None
    first = next_step(svc, inv)
    return first, WHY.get(first)


def age_link(conn, inv: Investigator) -> Optional[str]:
    """An applied or skipped adjustment remains reachable after the campaign disables Age."""
    s = age_rules.status(conn, inv)
    if s in (age_rules.PULP, age_rules.OFF):
        return None
    return AGE_LINK.get(s, "ag_nav_other")


__all__ = ["AGE_LINK", "PULP_ONLY", "PULP_ORDER", "ROW", "TITLES", "WHY", "age_link", "heading",
           "decision_available", "needs_archetype", "next_step", "pulp_next_step", "recoverable", "resume_at",
           "draft_control", "draft_direction", "step_to_draw"]
