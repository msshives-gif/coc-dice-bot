"""Eligibility shared by roll controls and typed healing receipts."""
from cocbot.event_kinds import PULP_HEAL as HEAL_EVENT
from cocbot.campaigns.records import resource_max, resource_value
from cocbot.campaigns.service import CampaignService
from cocbot.characters.collection import playing_campaign
from cocbot.pulp.states import DEAD, DYING, STABILISED, held
from cocbot.rolls.combined import as_skill
from cocbot.rolls.outcome import outcome
from cocbot.rulesets import PULP
from engine.table import recovery


def pulp_action_recorded(conn, key: str) -> bool:
    return conn.execute("SELECT 1 FROM pulp_events WHERE request_id=?", (key,)).fetchone() is not None


def hero_owns_roll(conn, roll, sides: bool = False) -> bool:
    """A Pulp hero's own roll whose Luck is the hero's (not a Keeper's or an outsider's roll in a campaign channel, nor
    a campaign participant's roll outside the campaign's channels, where its numbers cannot change). ``sides``:
    a side of an opposed roll counts too."""
    return (roll.rules.ruleset == PULP and roll.investigator_id is not None and roll.luck_scope != "none"
            and roll.replaced_by is None and (sides or roll.opposed_of is None)
            and not (roll.luck_scope == "personal" and playing_campaign(conn, roll.investigator_id)))


HEAL_SKILLS = ("first_aid", "medicine")


def heal_key(roll_id: int) -> str:
    return f"nb_heal:{roll_id}"


def heal_done(conn, roll_id: int) -> bool:
    return pulp_action_recorded(conn, heal_key(roll_id)) or conn.execute(
        "SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (HEAL_EVENT, int(roll_id))).fetchone() is not None


def personal_heal_closed(conn, roll_id: int, *, archived=False) -> str | None:
    """An applied Heal stands even if Archive later closed a second copy or forfeited Tick."""
    if heal_done(conn, roll_id):
        return "nb_heal_done"
    if archived or recovery.forfeited(conn, roll_id):
        return "archive_ended"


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
            and roll.subject_key in HEAL_SKILLS and outcome(roll).passed and not heal_done(conn, roll.id)
            and not recovery.forfeited(conn, roll.id)):
        return False
    return roll.luck_scope != "campaign" or bool(heal_candidates(conn, roll))


def heal_candidates(conn, roll):
    """In a campaign: the investigators the roll's healing can go to: the roller's own and every other active
    participant, those below their HP maximum only, the roller's own first."""
    svc = CampaignService(conn)
    rows = conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND status='active' "
                        "ORDER BY utc_epoch(joined_at) NULLS LAST, user_id", (int(roll.campaign_id),)).fetchall()
    out = []
    for (iid,) in rows:
        inv = svc._view(svc.participant(roll.campaign_id, iid))
        hp, top = resource_value(inv, "hp"), resource_max(inv, "hp")
        if hp is not None and top is not None and hp < top:
            out.append(inv)
    out = [i for i in out if DEAD not in held(conn, roll.campaign_id, i.id)]     # Dead heals nothing
    # the dying first (and the stabilised)
    dying = {i.id for i in out if {DYING, STABILISED} & set(held(conn, roll.campaign_id, i.id))}
    out.sort(key=lambda i: (i.id not in dying, i.id != roll.investigator_id))
    return out
