"""Reconcile insanity after a History revert, a Luck reduction or a restored belief cost.

Settle the marks and any Mythos refund in the caller's transaction. After a reduction,
rejudge the loss for its post once the corrections have committed.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import List, Optional, Tuple

from engine.storage.one_tx import one_tx
from cocbot.campaigns.hardened import undo_source
from cocbot.campaigns.sanity_day import (
    INDEFINITE, INT_LOSS, PERMANENT, SHOCK_IDS, TEMPORARY, DayState, Insanity, News,
    _NOT_WITHDRAWN, _insanity_event, _int, _judge, _reduction_gain, _reverted, _set,
    _source, _start_point, _window, assess, day_state, int_due, int_rolled, shock_loss,
)
from cocbot.campaigns.sanity_mythos import CTHULHU_MYTHOS
from cocbot.campaigns.service import CampaignService
from cocbot.characters.collection import touch
from cocbot.db import repo_investigators as repo
from cocbot.event_kinds import (
    SANITY_INSANITY as INSANITY,
    SANITY_MYTHOS as MYTHOS,
    SANITY_MYTHOS_BACK as MYTHOS_BACK,
    SANITY_WITHDRAWN as WITHDRAWN,
)
from engine.text.i18n import render


@dataclass(frozen=True)
class Withdrawal:
    """An insanity taken back after a revert or a reduction (docs/PULP.md "Sanity over a day"), and the Mythos gain made
    for it: given back (mythos: CM old, CM new, max SAN old, max SAN new) only while Cthulhu Mythos still has the value
    that gain left it with, else left to the Keeper (mythos_by_hand: CM after the gain, CM now)."""
    key: str
    label: str
    name: str
    mythos: Optional[Tuple[int, int, int, int]] = None
    mythos_by_hand: Optional[Tuple[int, int]] = None
    hardened_withdrawn: bool = False


@dataclass(frozen=True)
class StillHeld:
    """An insanity the bot set that the hero still holds after a revert or a reduction (day: the game day it was set)."""
    key: str
    label: str
    day: int


@dataclass(frozen=True)
class Settled:
    """What a revert or a reduction of a SAN change did to the bot's insanities, for its post."""
    name: str
    withdrawn: Tuple[Withdrawal, ...]
    held: Tuple[StillHeld, ...]
    set_now: Tuple[Insanity, ...]       # set by a revert that raised the day's total to the threshold, or at SAN 0
    state: DayState                     # the participant's day now
    earlier: Optional[int] = None       # the change was of this earlier game day: nothing judged for it
    san_zero: bool = False              # Sanity is 0 now (Permanently insane holds, whichever day it was)
    pulp: bool = False
    restored_loss: Optional[News] = None  # today's loss after undoing the Sanity returned by Luck
    of_loss: bool = False               # earlier is the day of the original loss, not of the change itself


def _withdraw(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int, insanity_event: int,
              key: str, label: str, condition: int) -> Withdrawal:
    conn = svc.conn
    conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                 "WHERE condition_id=? AND removed_at IS NULL", (str(actor_id), int(condition)))
    svc.log_event(campaign_id, actor_id, WITHDRAWN, investigator_id, key, label, None, ref_id=int(insanity_event))
    inv = repo.get(conn, int(investigator_id))
    m = conn.execute("SELECT event_id, old_value, new_value FROM campaign_events WHERE kind=? AND ref_id=? AND NOT "
                     "EXISTS (SELECT 1 FROM campaign_events b WHERE b.kind=? AND b.ref_id=campaign_events.event_id)",
                     (MYTHOS, int(insanity_event), MYTHOS_BACK)).fetchone()
    back = by_hand = None
    hardened_withdrawn = False
    if m is not None and inv is not None:
        before, after = _int(m[1]) or 0, _int(m[2]) or 0
        cm_now = int(inv.skills.get(CTHULHU_MYTHOS, 0) or 0)
        if cm_now == after and after > before:
            max_old = inv.derived().san_max
            touch(conn, int(investigator_id))
            repo.set_skill(conn, int(investigator_id), CTHULHU_MYTHOS, before)
            svc.log_event(campaign_id, actor_id, MYTHOS_BACK, investigator_id, CTHULHU_MYTHOS, cm_now, before,
                     ref_id=int(m[0]))
            hardened_withdrawn = undo_source(svc, campaign_id, investigator_id, actor_id, int(m[0]))
            max_new = repo.get(conn, int(investigator_id)).derived().san_max
            back = (cm_now, before, int(max_old or 0), int(max_new or 0))
        elif after > before:
            by_hand = (after, cm_now)
    return Withdrawal(key, label, inv.name if inv is not None else "?", back, by_hand, hardened_withdrawn)


def _loss_of_give_back(conn: sqlite3.Connection, pulp_event_id: Optional[int]) -> Optional[int]:
    """The loss a reduction's SAN give-back belongs to (its resource event), or None."""
    if not _reduction_gain(conn, pulp_event_id):
        return None
    r = conn.execute("SELECT json_extract(r.sanity_loss_json, '$.event_id') FROM pulp_events pe JOIN coc_sanity_losses r "
                     "ON pe.request_id = 'rs3-sanity-' || r.roll_id WHERE pe.event_id=?", (int(pulp_event_id),)).fetchone()
    return None if r is None or r[0] is None else int(r[0])


def settle_in_tx(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int, event_id: int,
                 raised: bool = False, reduced: bool = False) -> Settled:
    """After a SAN change was reverted or a loss reduced with Luck (inside the caller's transaction), one rule for the
    whole day (docs/PULP.md "Sanity over a day"):

    * a loss made today, reverted or reduced: an INT onset needs five points left across the encounter. An indefinite insanity
      set today goes when today's total is now under today's threshold, a permanent one set today when Sanity is
      above 0 again (whichever of today's losses was touched); a condition the Keeper already removed is left as it is;
    * a change of an earlier day (for a reduction's give-back, the day of its loss) changes no insanity
      and announces none: earlier is that day's number, for the post to say the Keeper corrects those marks;
    * raised (a gain reverted): the crossing a loss makes is judged again, on the day the total rose;
    * reduced (a loss reduced with Luck; event_id is the loss): of_loss says earlier is that loss's day, as for the
      reverted give-back of a reduction, so the post dates the original loss rather than the change;
    * whatever was withdrawn on the way, Sanity left at 0 holds Permanently insane (set when not held).
    Every bot insanity the hero still holds is listed (held), for the post to say so."""
    conn = svc.conn
    today = _start_point(conn, campaign_id, investigator_id)
    out: List[Withdrawal] = []
    set_now: List[Insanity] = []
    restored_loss = None
    earlier: Optional[int] = None
    of_loss = False
    p = svc.participant(campaign_id, investigator_id)
    if raised:
        r = conn.execute("SELECT ref_id FROM campaign_events WHERE event_id=?", (int(event_id),)).fetchone()
        loss = _loss_of_give_back(conn, r[0] if r is not None else None)
        if loss is not None and loss <= today:
            earlier = _window(conn, campaign_id, investigator_id, loss)[2]
            of_loss = True
        elif loss is not None:
            lo = conn.execute("SELECT old_value, new_value FROM campaign_events WHERE event_id=?", (loss,)).fetchone()
            o, n = (_int(lo[0]), _int(lo[1])) if lo is not None else (None, None)
            if o is not None and n is not None and n < o and not _reverted(conn, loss):
                last = conn.execute("SELECT MAX(event_id) FROM campaign_events").fetchone()[0] or 0
                found, state, left = _judge(svc, actor_id, campaign_id, investigator_id, loss, o, n, "en")
                # only what this judging set: an insanity found again is held already, not news
                set_now += [i for i in found if not i.held and i.key in (INDEFINITE, PERMANENT) and i.event_id > last]
                if p is not None and p.status == "active":
                    restored_loss = News(campaign_id, investigator_id, svc._view(p).name, str(p.user_id),
                                         svc.channel_rules(campaign_id)[1].ruleset, loss, left, o - left, state,
                                         tuple(set_now), int_rolled(conn, campaign_id, investigator_id, loss),
                                         int_typed=int_due(conn, campaign_id, investigator_id) == loss)
        elif int(event_id) <= today:
            earlier = _window(conn, campaign_id, investigator_id, int(event_id))[2]
        elif int(event_id) > today:
            st = day_state(conn, campaign_id, investigator_id)
            done = _insanity_event(conn, campaign_id, investigator_id, INDEFINITE, after=st.start_event)
            if done is None and st.threshold is not None and st.lost >= st.threshold:
                ins = _set(svc, actor_id, campaign_id, investigator_id, INDEFINITE, render("s2_cond_indefinite", "en"),
                           int(event_id), True)
                if not ins.held:
                    set_now.append(ins)
    elif int(event_id) > today:
        st = day_state(conn, campaign_id, investigator_id)
        san = None if p is None or p.san is None else int(p.san)
        reverted = _reverted(conn, event_id)
        rows = conn.execute(
            "SELECT e.event_id, e.field, e.new_value, e.old_value, e.ref_id FROM campaign_events e JOIN "
            "campaign_conditions c ON c.condition_id = CAST(e.old_value AS INTEGER) WHERE e.campaign_id=? AND "
            "e.investigator_id=? AND e.kind=? AND e.old_value IS NOT NULL AND c.removed_at IS NULL AND e.event_id>? "
            "AND c.carried IS NULL"     # an insanity that arrived with the join is not today's
            + _NOT_WITHDRAWN.replace("campaign_events.event_id", "e.event_id") + " ORDER BY e.event_id",
            (int(campaign_id), int(investigator_id), INSANITY, today)).fetchall()
        for ins, key, label, cond, ref in rows:
            if key == TEMPORARY:
                gone = reverted and _int(ref) == int(event_id)
                if ref and _source(conn, int(ref)) == _source(conn, event_id) and int_rolled(
                        conn, campaign_id, investigator_id, event_id):
                    gone = shock_loss(conn, event_id) < INT_LOSS
            elif key == INDEFINITE:
                gone = st.threshold is None or st.lost < st.threshold
            else:
                gone = san is not None and san > 0
            if gone:
                out.append(_withdraw(svc, actor_id, campaign_id, investigator_id, int(ins), key, label, int(cond)))
    else:
        earlier = _window(conn, campaign_id, investigator_id, int(event_id))[2]
    p = svc.participant(campaign_id, investigator_id)
    if p is not None and p.san is not None and int(p.san) <= 0 and not any(i.key == PERMANENT for i in set_now) and \
            conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND bot_key=? AND "
                         "removed_at IS NULL", (int(campaign_id), int(investigator_id), PERMANENT)).fetchone() is None:
        set_now.append(_set(svc, actor_id, campaign_id, investigator_id, PERMANENT, render("s2_cond_permanent", "en"),
                            int(event_id), True))           # Sanity 0 means permanent
    held = []
    for cond, key, label in conn.execute("SELECT condition_id, bot_key, label FROM campaign_conditions WHERE "
                                         "campaign_id=? AND investigator_id=? AND bot_key IN ('indefinite', "
                                         "'temporary', 'permanent') AND removed_at IS NULL ORDER BY condition_id", (int(campaign_id), int(investigator_id))):
        ev = conn.execute("SELECT MIN(event_id) FROM campaign_events WHERE kind=? AND old_value=?",
                          (INSANITY, str(cond))).fetchone()[0]
        if ev is not None and any(i.event_id == int(ev) for i in set_now):
            continue                    # just set by this revert: its own line says so
        day = _window(conn, campaign_id, investigator_id, int(ev))[2] if ev is not None else 0
        held.append(StillHeld(key, label, day))
    inv = repo.get(conn, int(investigator_id))
    return Settled(inv.name if inv is not None else "?", tuple(out), tuple(held), tuple(set_now),
                   day_state(conn, campaign_id, investigator_id), earlier,
                   p is not None and p.san is not None and int(p.san) <= 0,
                   svc.channel_rules(campaign_id)[1].ruleset == "pulp", restored_loss,
                   of_loss or (reduced and earlier is not None))


def rejudge(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int, event_id: int,
            lang: str) -> Tuple[Settled, Optional[News]]:
    """A loss reduced with Luck: the day settled (settle_in_tx), then the loss is judged again (its post)."""
    svc = CampaignService(conn)
    with one_tx(conn):
        out = settle_in_tx(svc, actor_id, campaign_id, investigator_id, event_id, reduced=True)
        # Compare after withdrawing any Mythos gain tied to an insanity the reduction undid.
        undo_source(svc, campaign_id, investigator_id, actor_id, event_id, reduced=True)
    return out, assess(conn, actor_id, campaign_id, investigator_id, event_id, lang)


def restore_temporary(svc, actor, news: News) -> Optional[Insanity]:
    """Replay only an onset withdrawn by History. A Keeper's manual removal still stands.
    The onset itself records the duration, including when Luck or a push made INT succeed."""
    row = svc.conn.execute(
        "SELECT e.new_value, w.event_id FROM campaign_events e LEFT JOIN campaign_events w "
        "ON w.kind=:withdrawn AND w.ref_id=e.event_id WHERE e.kind=:kind AND e.field=:key "
        f"AND e.ref_id IN ({SHOCK_IDS}) ORDER BY e.event_id DESC LIMIT 1",
        dict(withdrawn=WITHDRAWN, kind=INSANITY, key=TEMPORARY, first=_source(svc.conn, news.event_id))).fetchone()
    if row and row[1]:
        return _set(svc, actor, news.campaign_id, news.investigator_id, TEMPORARY, row[0], news.event_id, False)
    return None


def can_restore(conn, cid, iid, condition):
    """An ended mark was absent when a loss was corrected. Check its own
    origin now, using the same encounter and day as a held mark."""
    row = conn.execute(
        "SELECT e.event_id, e.field, e.ref_id FROM campaign_events e JOIN campaign_conditions c "
        "ON c.condition_id=CAST(e.old_value AS INTEGER) WHERE e.kind=? AND e.campaign_id=? "
        "AND e.investigator_id=? AND c.condition_id=? AND c.carried IS NULL",
        (INSANITY, cid, iid, condition)).fetchone()
    if not row:  # imported or carried, with no local loss to undo
        return True
    onset, key, cause = row
    if conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (WITHDRAWN, onset)).fetchone():
        return False
    if key == TEMPORARY:
        return shock_loss(conn, cause) >= INT_LOSS
    if key == INDEFINITE:
        st = day_state(conn, cid, iid, at_event=onset)
        return st.threshold is not None and st.lost >= st.threshold
    return repo.get(conn, iid).san == 0
