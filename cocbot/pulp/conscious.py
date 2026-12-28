"""Staying conscious with Luck (Pulp Cthulhu p. 61; docs/PULP.md 2.6).

The spend answers a failed CON roll to stay conscious, or being knocked out (automatic unconsciousness: 0 hit points,
dying included; ours). In a campaign, paying for a round lifts the Unconscious mark the bot holds (the failed roll's,
or the one from reaching 0): a condition_remove line plus a LIFT line naming the mark, so it can be put back. The bot
does not follow rounds: the post offers the next round at its cost, and "Falls unconscious" (the player, or a Keeper)
puts the lifted mark back when the hero stops paying. Outside a campaign the bot holds no marks: the table keeps track.

Every writer here runs inside its caller's transaction.
"""
from __future__ import annotations

from cocbot.db import history
from cocbot import event_kinds as ek
from cocbot.event_kinds import CONSCIOUS_LIFT as LIFT, CONSCIOUS_FALL as FALL
import dataclasses
from typing import Optional, Tuple


def live_lift(conn, campaign_id: int, investigator_id: int) -> Optional[Tuple[int, int, str, str]]:
    """(LIFT line, condition, key, when) of the mark lifted by Luck that is still lifted and not yet put back by
    Falls unconscious; None when there is none. A lift whose wound no longer stands is none either:
    the hit that set the mark was reverted, the mark's own line or the lift's removal was reverted, or the mark would
    no longer fit the sheet (the Unconscious from 0 above 0 hit points)."""
    r = _latest_lift(conn, campaign_id, investigator_id)
    if r is None:
        return None
    line, cond, key, at = int(r[0]), int(r[1]), str(r[2]), str(r[3])
    if not _stands(conn, campaign_id, investigator_id, line, cond, key):
        return None
    return line, cond, key, at


def _stands(conn, campaign_id: int, investigator_id: int, line: int, cond: int, key: str) -> bool:
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp import states as S
    src = conn.execute("SELECT state_source FROM campaign_conditions WHERE condition_id=?", (cond,)).fetchone()
    if src is not None and src[0] is not None:
        hit = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE event_id=?",
                           (int(src[0]),)).fetchone()
        if hit is None or hit[0] is not None:
            return False                    # the hit the mark came from was reverted
    added = conn.execute(f"SELECT reverted_by_event_id FROM campaign_events WHERE kind='{ek.CONDITION_ADD}' AND ref_id=? "
                         "ORDER BY event_id LIMIT 1", (cond,)).fetchone()
    if added is not None and added[0] is not None:
        return False                        # the mark itself was taken back
    removal = conn.execute(f"SELECT reverted_by_event_id FROM campaign_events WHERE kind='{ek.CONDITION_REMOVE}' AND ref_id=? "
                           "AND event_id < ? ORDER BY event_id DESC LIMIT 1", (cond, int(line))).fetchone()
    if removal is not None and removal[0] is not None:
        return False                        # the lift's removal was reverted (the mark is back, or went another way)
    svc = CampaignService(conn)
    h = S.held(conn, campaign_id, investigator_id)
    return S.fits(svc, campaign_id, investigator_id, key, S._hp(svc, campaign_id, investigator_id), h,
                  S._pulp(svc, campaign_id))


def _latest_lift(conn, campaign_id: int, investigator_id: int):
    r = conn.execute("SELECT e.event_id, e.ref_id, e.field, e.created_at FROM campaign_events e "
                     "JOIN campaign_conditions c ON c.condition_id = e.ref_id "
                     "WHERE e.kind=? AND e.campaign_id=? AND e.investigator_id=? AND c.removed_at IS NOT NULL "
                     "AND NOT EXISTS (SELECT 1 FROM campaign_events f WHERE f.kind=? AND f.ref_id=e.ref_id "
                     "AND f.event_id > e.event_id) ORDER BY e.event_id DESC LIMIT 1",
                     (LIFT, int(campaign_id), int(investigator_id), FALL)).fetchone()
    return r


def why_not(conn, campaign_id: int, investigator_id: int) -> Optional[str]:
    """Why a round of staying conscious buys nothing the bot can see (a string code), or None: the hero holds an
    Unconscious mark (lifted by the spend) or is kept awake by an earlier round (a lifted mark)."""
    from cocbot.pulp.states import DEAD, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO, held
    h = held(conn, campaign_id, investigator_id)
    if DEAD in h:
        return "dead"
    if UNCONSCIOUS_CON in h or UNCONSCIOUS_ZERO in h or live_lift(conn, campaign_id, investigator_id) is not None:
        return None
    return "awake"


def lift(svc, campaign_id: int, investigator_id: int, actor_id: object, round_number: int):
    """A round paid: the Unconscious mark held is lifted (a condition_remove line and a LIFT line). Returns the state
    changes (empty when none was held: an earlier round lifted it, or nothing to lift)."""
    from cocbot.pulp import states as S
    h = S.held(svc.conn, campaign_id, investigator_id)
    key = next((k for k in (S.UNCONSCIOUS_CON, S.UNCONSCIOUS_ZERO) if k in h), None)
    if key is None or S.DEAD in h:
        return ()
    who = S._who(svc.conn, campaign_id, investigator_id)
    change = dataclasses.replace(S._remove(svc, campaign_id, investigator_id, h[key], actor_id, who), lifted=True)
    svc.log_event(campaign_id, actor_id, LIFT, investigator_id, key, None, str(int(round_number)), ref_id=h[key].condition_id)
    return (change,)


def already_back(conn, campaign_id: Optional[int], investigator_id: Optional[int]) -> bool:
    """Nothing is lifted now, and the newest Falls unconscious put its mark back and that mark is
    still held: a second press has nothing to do but say so."""
    if campaign_id is None or investigator_id is None or live_lift(conn, campaign_id, investigator_id) is not None:
        return False
    r = conn.execute("SELECT e.new_value, c.removed_at FROM campaign_events e JOIN campaign_conditions c ON "
                     "c.condition_id = e.ref_id WHERE e.kind=? AND e.campaign_id=? AND e.investigator_id=? "
                     "ORDER BY e.event_id DESC LIMIT 1", (FALL, int(campaign_id), int(investigator_id))).fetchone()
    return r is not None and r[0] == "back" and r[1] is None


def fall(svc, campaign_id: int, investigator_id: int, actor_id: object):
    """The hero stops paying: the lifted mark is put back (its removal line marked reverted), when it still fits and no
    Unconscious or Dead is held. Returns (changes, put back: bool); nothing lifted: ((), False)."""
    from cocbot.pulp import states as S
    lifted = live_lift(svc.conn, campaign_id, investigator_id)
    if lifted is None:
        return (), False
    _line, cond, key, _at = lifted
    h = S.held(svc.conn, campaign_id, investigator_id)
    ok = (S.DEAD not in h and not ({S.UNCONSCIOUS_CON, S.UNCONSCIOUS_ZERO} & set(h))
          and S.fits(svc, campaign_id, investigator_id, key, S._hp(svc, campaign_id, investigator_id), h,
                     S._pulp(svc, campaign_id)))
    svc.log_event(campaign_id, actor_id, FALL, investigator_id, key, None, "back" if ok else "gone", ref_id=cond)
    if not ok:
        return (), False
    removal = svc.conn.execute(f"SELECT event_id FROM campaign_events WHERE kind='{ek.CONDITION_REMOVE}' AND ref_id=? AND "
                               "reverted_by_event_id IS NULL ORDER BY event_id DESC LIMIT 1", (cond,)).fetchone()
    svc.conn.execute("UPDATE campaign_conditions SET removed_by=NULL, removed_at=NULL WHERE condition_id=?", (cond,))
    back = svc.log_event(campaign_id, actor_id, ek.REVERT, investigator_id, "condition", None, S.LABELS[key], None,
                    ref_id=cond, reverts=None if removal is None else int(removal[0]))
    if removal is not None:
        history.reverse(svc.conn, back, int(removal[0]))
    who = S._who(svc.conn, campaign_id, investigator_id)
    return (S.StateChange(key, True, int(campaign_id), int(investigator_id), *who, restored=True),), True


__all__ = ["FALL", "LIFT", "already_back", "fall", "lift", "live_lift", "why_not"]


def gone_in(conn, campaign_id: Optional[int], investigator_id: Optional[int], name: str):
    """Why a Stay conscious (Luck) button no longer applies for the hero now (a Msg; None: it does), read at the press
    and again at Confirm. (p. 61): the spend answers a failed CON roll or being knocked out, so in a
    campaign it applies while the hero holds an Unconscious mark or is kept awake by an earlier round, and not
    once they left the campaign or are marked Dead. On the personal sheet the bot holds no marks: it always applies."""
    from cocbot.campaigns.service import CampaignService
    from engine.text.i18n import Msg
    if investigator_id is None or campaign_id is None:
        return None
    p = CampaignService(conn).participant(campaign_id, investigator_id)
    if p is None or p.status != "active":
        return Msg("rs3_left", name=name)
    why = why_not(conn, campaign_id, investigator_id)
    return None if why is None else Msg(f"sw_w_conscious_{why}", name=name)


def wake_refusal(conn, campaign_id: int, investigator_id: int, since: int, name: str):
    """Why an old Wakes up no longer applies, read at the press: the patient at 0 hit points, Dying,
    Dead or Unconscious from 0 now, or hit since the heal its post was for (a later loss of hit points that stands)."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp.states import DEAD, DYING, UNCONSCIOUS_ZERO, held
    from engine.text.i18n import Msg
    p = CampaignService(conn).participant(campaign_id, investigator_id)
    if (p is None or p.hp is None or int(p.hp) <= 0
            or {DEAD, DYING, UNCONSCIOUS_ZERO} & set(held(conn, campaign_id, investigator_id))):
        return Msg("fx16c_wake_down", name=name)
    hit = conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND event_id>? AND "
                       f"field='hp' AND reverted_by_event_id IS NULL AND ((kind='{ek.HP_HIT}' AND old_value!='ignore') OR (kind='{ek.RESOURCE}' AND "
                       "CAST(new_value AS INTEGER) < CAST(old_value AS INTEGER))) LIMIT 1",
                       (int(campaign_id), int(investigator_id), int(since))).fetchone()
    return None if hit is None else Msg("fx16c_wake_hurt", name=name)
