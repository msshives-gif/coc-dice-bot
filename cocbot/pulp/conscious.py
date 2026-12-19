"""Sweep W, W2: staying conscious with Luck (Pulp Cthulhu p. 61; docs/PULP.md 2.6).

The spend answers a failed CON roll to stay conscious, or being knocked out (automatic unconsciousness: 0 hit points,
dying included; ours). In a campaign, paying for a round lifts the Unconscious mark the bot holds (the failed roll's,
or the one from reaching 0): a condition_remove line plus a LIFT line naming the mark, so it can be put back. The bot
does not follow rounds: the post offers the next round at its cost, and "Falls unconscious" (the player, or a Keeper)
puts the lifted mark back when the hero stops paying. Outside a campaign the bot holds no marks: the table keeps track.

Every writer here runs inside its caller's transaction.
"""
from __future__ import annotations

import dataclasses
from typing import Optional, Tuple

LIFT = "conscious_lift"     # ref_id: the condition lifted; field: its key; new_value: the round paid
FALL = "conscious_fall"     # ref_id: the condition put back (or the one that could not be); new_value: back | gone


def live_lift(conn, campaign_id: int, investigator_id: int) -> Optional[Tuple[int, int, str, str]]:
    """(LIFT line, condition, key, when) of the mark lifted by Luck that is still lifted and not yet put back by
    Falls unconscious; None when there is none. A lift whose wound no longer stands is none either (sweep W review):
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
    added = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE kind='condition_add' AND ref_id=? "
                         "ORDER BY event_id LIMIT 1", (cond,)).fetchone()
    if added is not None and added[0] is not None:
        return False                        # the mark itself was taken back
    removal = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE kind='condition_remove' AND ref_id=? "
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
    svc._log(campaign_id, actor_id, LIFT, investigator_id, key, None, str(int(round_number)), ref_id=h[key].condition_id)
    return (change,)


def already_back(conn, campaign_id: Optional[int], investigator_id: Optional[int]) -> bool:
    """Fix run FX12A, A-3: nothing is lifted now, and the newest Falls unconscious put its mark back and that mark is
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
    svc._log(campaign_id, actor_id, FALL, investigator_id, key, None, "back" if ok else "gone", ref_id=cond)
    if not ok:
        return (), False
    removal = svc.conn.execute("SELECT event_id FROM campaign_events WHERE kind='condition_remove' AND ref_id=? AND "
                               "reverted_by_event_id IS NULL ORDER BY event_id DESC LIMIT 1", (cond,)).fetchone()
    svc.conn.execute("UPDATE campaign_conditions SET removed_by=NULL, removed_at=NULL WHERE condition_id=?", (cond,))
    back = svc._log(campaign_id, actor_id, "revert", investigator_id, "condition", None, S.LABELS[key], None,
                    ref_id=cond, reverts=None if removal is None else int(removal[0]))
    if removal is not None:
        svc.conn.execute("UPDATE campaign_events SET reverted_by_event_id=? WHERE event_id=?", (back, int(removal[0])))
    who = S._who(svc.conn, campaign_id, investigator_id)
    return (S.StateChange(key, True, int(campaign_id), int(investigator_id), *who, restored=True),), True


__all__ = ["FALL", "LIFT", "already_back", "fall", "lift", "live_lift", "why_not"]
