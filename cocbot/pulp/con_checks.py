"""Identify and judge Pulp CON checks to stay conscious or survive while Dying."""
from __future__ import annotations

from typing import Optional

from cocbot import event_kinds as ek
from cocbot.event_kinds import DYING_ROLL
from cocbot.rolls.outcome import outcome
from cocbot.pulp import rules as R
from cocbot.pulp.states import (
    DEAD, DYING, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO, _pulp, con_failed, drop_unfit, dying_failed, held,
)

STALE = "stale"                 # the Dying mark no longer fitted (old_value: the hit points then); removed


def dying_roll_outcome(conn, roll_id: int) -> Optional[str]:
    r = conn.execute("SELECT new_value FROM campaign_events WHERE kind=? AND ref_id=?",
                     (DYING_ROLL, int(roll_id))).fetchone()
    return None if r is None else r[0]


def judge_dying_roll(conn, roll, force: bool = False) -> Optional[str]:
    """An ordinary CON check made by a hero marked Dying in that campaign (Pulp) is the dying roll, read once when it
    is made: a failure marks Dead in place of Dying ("died"), a success holds on ("held"). A hero above 0 hit points
    loses the Dying mark that no longer fits instead, and nothing is judged (STALE). None: not a dying
    roll. force: the Keeper's open roll for the hero (the dying button pressed for them) is read too."""
    from cocbot.campaigns.service import CampaignService
    if (getattr(roll, "subject_kind", None) != "characteristic" or getattr(roll, "subject_key", None) != "CON"
            or (getattr(roll, "luck_scope", None) != "campaign" and not force) or roll.campaign_id is None
            or roll.investigator_id is None or getattr(roll, "combined", None) is not None):
        return None
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        svc = CampaignService(conn)
        p = svc._participant(roll.campaign_id, roll.investigator_id)
        done = dying_roll_outcome(conn, roll.id)
        if (done is not None or p is None or p.status != "active" or not _pulp(svc, roll.campaign_id)
                or DYING not in held(conn, roll.campaign_id, roll.investigator_id)):
            conn.rollback()
            return done
        keys, hp, _name = drop_unfit(svc, roll.campaign_id, roll.investigator_id, roll.user_id)
        if DYING in keys:               # Dying above 0 hit points no longer fits; nothing is judged
            svc._log(roll.campaign_id, roll.user_id, DYING_ROLL, roll.investigator_id, "con", hp, STALE,
                     ref_id=int(roll.id))
            conn.commit()
            return STALE
        from cocbot.pulp import judged
        status = "held" if outcome(roll).regular_passed else "died"
        svc._log(roll.campaign_id, roll.user_id, DYING_ROLL, roll.investigator_id, "con", None, status,
                 ref_id=int(roll.id))
        judged.judge(svc, roll, judged.DYING, roll.campaign_id, roll.investigator_id,
                     lambda: dying_failed(svc, roll.campaign_id, roll.investigator_id, roll.user_id))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return status


def con_owed(conn, campaign_id: int, investigator_id: int) -> Optional[int]:
    """(Pulp Cthulhu p. 66): the hit (its campaign event) whose CON roll to stay conscious is still owed:
    a hit point loss in the campaign, not reverted, of at least half the maximum that left the hero above 0, with no
    such CON roll judged since. Only the latest adjustment on this game day qualifies.
    A linked MP shortfall and its preceding hit belong to the same adjustment."""
    from cocbot.campaigns.hits import injury_events
    from cocbot.campaigns.records import resource_max
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp import judged as J
    svc = CampaignService(conn)
    p = svc._participant(campaign_id, investigator_id)
    if p is None:
        return None
    top = resource_max(svc._view(p), "hp")
    if top is None or int(top) < 1:
        return None
    last = conn.execute("SELECT COALESCE(MAX(event_id), 0) FROM campaign_events WHERE kind=? AND field=? AND "
                        "campaign_id=? AND investigator_id=?",
                        (ek.JUDGED_ROLL, J.CON, int(campaign_id), int(investigator_id))).fetchone()[0]
    from cocbot.campaigns.sanity_day import current_day
    # An absorbed replacement points back to the original hit. Skip both sides of
    # that reversal, without looking past ordinary History reverts or healing.
    rows = conn.execute("SELECT event_id, kind, old_value, new_value, reverted_by_event_id, ref_id, magic_after "
                        "FROM campaign_events e WHERE field='hp' AND campaign_id=? AND investigator_id=? "
                        "AND NOT EXISTS (SELECT 1 FROM campaign_events a WHERE a.campaign_id=e.campaign_id "
                        "AND a.investigator_id=e.investigator_id AND a.field='absorbed' "
                        "AND a.ref_id=COALESCE(e.reverts_event_id, e.event_id)) "
                        "ORDER BY event_id DESC LIMIT 2", (campaign_id, investigator_id)).fetchall()
    injuries = {event for event, _ in injury_events(conn, campaign_id, investigator_id)}
    for ev, kind, old, new, reverted, ref, prior in rows:
        if (kind != ek.RESOURCE or reverted is not None or ev not in injuries or ev <= last
                or ev <= current_day(conn, campaign_id)[0]):
            return None
        try:
            old, new = int(old), int(new)
        except (TypeError, ValueError):
            return None
        if 1 <= new < old and R.wound_outcome(int(top), old, old - new).outcome == "con_roll":
            return int(ev)
        if not prior or new <= 0 or prior != rows[-1][0]:
            break
    return None


def con_roll_due(conn, campaign_id: int, investigator_id: int) -> Optional[int]:
    """con_owed, while the hero can still make the roll now: an active participant of a Pulp campaign,
    above 0 hit points, not marked Unconscious, Dying or Dead. None otherwise."""
    from cocbot.campaigns.service import CampaignService
    svc = CampaignService(conn)
    p = svc._participant(campaign_id, investigator_id)
    if p is None or p.status != "active" or not _pulp(svc, campaign_id) or p.hp is None or int(p.hp) <= 0:
        return None
    if {DYING, DEAD, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO} & set(held(conn, campaign_id, investigator_id)):
        return None
    return con_owed(conn, campaign_id, investigator_id)


def judge_con_roll(conn, roll) -> Optional[str]:
    """(Pulp Cthulhu p. 66): an ordinary CON check made by a Pulp hero whose CON roll to stay conscious is
    due (con_roll_due) is that roll, read once when it is made, as the wound's Roll CON button reads it (cocbot.pulp.
    judged, kind CON): a failure marks Unconscious ("failed"), a success "held". None: not such a roll."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp import judged as J
    if (getattr(roll, "subject_kind", None) != "characteristic" or getattr(roll, "subject_key", None) != "CON"
            or getattr(roll, "luck_scope", None) != "campaign" or roll.campaign_id is None
            or roll.investigator_id is None or roll.replaced_by is not None
            or getattr(roll, "combined", None) is not None):     # never a combined roll
        return None
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        svc = CampaignService(conn)
        cid, iid = int(roll.campaign_id), int(roll.investigator_id)
        hit = None if J.judged(conn, roll.id) is not None else con_roll_due(conn, cid, iid)
        if hit is None:
            conn.rollback()
            return None
        J.judge(svc, roll, J.CON, cid, iid, lambda: con_failed(svc, cid, iid, roll.user_id, hit))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return "held" if outcome(roll).regular_passed else "failed"
