"""Sanity over a game day (docs/PULP.md "Sanity over a day"; Keeper Rulebook pp. 155-156, 164).

Everything here is read from, or written to, the campaign's own record (campaign_events) and its conditions:

* The game day. A "game_day" event (no investigator; its new value is the day's number) begins one: written when the
  campaign is created (day 1), by /keeper day (begin_day), and by migration 118 for a campaign made before it. A
  participant's day begins at the later of the latest game_day and their latest "join" (ours: a new participant's
  day begins when they join).
* The day's total (day_state): the Sanity lost since the day began, from the "resource" events of SAN, the record
  every writer leaves (the Keeper's "Sanity loss" button, /pulp sanity, /adjust, /keeper adjust, the Keeper's adjust,
  a table's Apply, a bout's fixed loss). Losses only: a gain does not lower it, a loss the Keeper reverted does not
  count (ours). One exception: a loss reduced with Luck afterwards (the "Reduce with Luck" of a Sanity roll's loss, a
  resource gain whose ref_id is its pulp_events row) counts as what is left of it (ours). The Sanity at the day's
  start is SAN before the first SAN change since then, else SAN now.
* The states (assess, int_result): an insanity the bot found is a "sanity_insanity" event (field: indefinite,
  temporary or permanent; ref_id: the loss event; new value: the condition's label) and a condition with a bot_key
  (migration 118). Indefinite once per day, permanent once per loss reaching 0, temporary once per loss (its INT roll
  is a "sanity_int" event with ref_id the loss). They inform and never refuse: the Keeper removes a condition as any
  other.
* The Mythos (mythos): once per insanity (a "sanity_mythos" event with ref_id the sanity_insanity event), +5 Cthulhu
  Mythos the first time for the investigator (across campaigns), +1 after that; Maximum Sanity falls with it, and a
  stored current Sanity above the new maximum is lowered ("sanity_mythos_san", not a loss).
"""
from __future__ import annotations

import sqlite3
import json
import re as _re
from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot import event_kinds as ek
from cocbot.event_kinds import (
    GAME_DAY,
    SANITY_INSANITY as INSANITY,
    SANITY_INT as INT_ROLL,
    SANITY_MYTHOS as MYTHOS,
    SANITY_MYTHOS_SAN as MYTHOS_SAN,
    SANITY_WITHDRAWN as WITHDRAWN,
    SANITY_MYTHOS_BACK as MYTHOS_BACK,
    SANITY_BOUT_AGAIN as BOUT_AGAIN,
    SANITY_INT_AFTER as INT_LUCK,
)
from cocbot.rolls.outcome import outcome
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.service import CampaignService
from cocbot.characters.collection import touch
from cocbot.errors import CharacterError, InvalidState, NotFound
from cocbot.db import repo_investigators as repo
from cocbot.i18n import Msg, render
from cocbot.mechanics import dice

INDEFINITE, TEMPORARY, PERMANENT = "indefinite", "temporary", "permanent"
INT_LOSS = 5                    # one loss of 5 or more calls for an INT roll (Keeper Rulebook p. 155)
MYTHOS_FIRST, MYTHOS_LATER = 5, 1     # p. 164
CTHULHU_MYTHOS = "cthulhu_mythos"


def _int(text) -> Optional[int]:
    try:
        return int(str(text))
    except (TypeError, ValueError):
        return None


def _label_lang(lang: str) -> str:
    return lang if lang in ("en", "zh") else "en"


# --- the game day ---------------------------------------------------------------------------------------------

def current_day(conn: sqlite3.Connection, campaign_id: int) -> Tuple[int, int]:
    """(event id, number) of the campaign's latest game day; (0, 0) when none was ever begun."""
    r = conn.execute("SELECT event_id, new_value FROM campaign_events WHERE campaign_id=? AND kind=? "
                     "ORDER BY event_id DESC LIMIT 1", (int(campaign_id), GAME_DAY)).fetchone()
    return (0, 0) if r is None else (int(r[0]), _int(r[1]) or 0)


def days_kept(conn: sqlite3.Connection, campaign_id: int) -> bool:
    """Creation seeds day 1. Only /keeper day advances the counter."""
    return current_day(conn, campaign_id)[1] > 1


def _start_point(conn: sqlite3.Connection, campaign_id: int, investigator_id: int) -> int:
    day_event, _ = current_day(conn, campaign_id)
    r = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
                     f"AND kind='{ek.JOIN}'", (int(campaign_id), int(investigator_id))).fetchone()
    return max(day_event, int(r[0] or 0))


def _window(conn: sqlite3.Connection, campaign_id: int, investigator_id: int,
            at_event: Optional[int]) -> Tuple[int, Optional[int], int]:
    """(start, end, day number) of the participant's day that holds event at_event (None: the day now): it begins
    after the later of the game day and the participant's join before it, and ends at the next of either."""
    if at_event is None:
        return _start_point(conn, campaign_id, investigator_id), None, current_day(conn, campaign_id)[1]
    cid, iid, ev = int(campaign_id), int(investigator_id), int(at_event)
    day = conn.execute("SELECT event_id, new_value FROM campaign_events WHERE campaign_id=? AND kind=? AND event_id<? "
                       "ORDER BY event_id DESC LIMIT 1", (cid, GAME_DAY, ev)).fetchone()
    join = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
                        f"AND kind='{ek.JOIN}' AND event_id<?", (cid, iid, ev)).fetchone()
    start = max(int(day[0]) if day else 0, int(join[0] or 0))
    end = conn.execute("SELECT MIN(event_id) FROM campaign_events WHERE campaign_id=? AND event_id>? AND "
                       f"(kind=? OR (kind='{ek.JOIN}' AND investigator_id=?))", (cid, ev, GAME_DAY, iid)).fetchone()[0]
    return start, None if end is None else int(end), (_int(day[1]) or 0) if day else 0


def _reverted(conn: sqlite3.Connection, event_id: int) -> bool:
    r = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE event_id=?", (int(event_id),)).fetchone()
    return r is None or r[0] is not None


def _reduction_of(conn: sqlite3.Connection, loss_event: int):
    """The Luck reduction of a Sanity roll's loss (its pulp_events row: id, the loss left), or None."""
    r = conn.execute("SELECT pe.event_id, pe.detail_json FROM rolls r JOIN pulp_events pe "
                     "ON pe.request_id = 'rs3-sanity-' || r.roll_id "
                     "WHERE r.sanity_loss_json IS NOT NULL AND json_extract(r.sanity_loss_json, '$.event_id')=?",
                     (int(loss_event),)).fetchone()
    if r is None:
        return None
    left = json.loads(r[1] or "{}").get("sanity_loss_after")
    return (int(r[0]), None if left is None else int(left))


def reduced_to(conn: sqlite3.Connection, loss_event: int) -> Optional[int]:
    """What is left of a loss reduced with Luck (None: not reduced, or the Sanity it gave back was reverted)."""
    red = _reduction_of(conn, loss_event)
    if red is None or red[1] is None:
        return None
    back = conn.execute(f"SELECT event_id FROM campaign_events WHERE kind='{ek.RESOURCE}' AND field='san' AND ref_id=?",
                        (red[0],)).fetchone()
    if back is not None and _reverted(conn, int(back[0])):
        return None
    return red[1]


def _reduction_gain(conn: sqlite3.Connection, pulp_event_id: Optional[int]) -> bool:
    """Whether a SAN gain keyed to this pulp_events row is the give-back of a Sanity roll's reduction (counted with
    its loss, on the loss's day)."""
    if not pulp_event_id:
        return False
    r = conn.execute("SELECT request_id FROM pulp_events WHERE event_id=?", (int(pulp_event_id),)).fetchone()
    return r is not None and str(r[0] or "").startswith("rs3-sanity-")


def loss_left(conn: sqlite3.Connection, loss_event: int) -> int:
    """What a SAN loss still counts for: 0 once reverted; after a reduction with Luck, what is left of it (never
    more than was taken); else what was taken."""
    r = conn.execute("SELECT old_value, new_value, reverted_by_event_id FROM campaign_events WHERE event_id=?",
                     (int(loss_event),)).fetchone()
    if r is None or r[2] is not None:
        return 0
    o, n = _int(r[0]), _int(r[1])
    if o is None or n is None or n >= o:
        return 0
    left = reduced_to(conn, loss_event)
    return o - n if left is None else min(o - n, left)


@dataclass(frozen=True)
class DayState:
    day: int
    start_event: int              # the participant's day began after this event
    start_san: Optional[int]
    lost: int                     # Sanity lost since then (losses only, reverted ones left out)

    @property
    def threshold(self) -> Optional[int]:
        """The smallest total that is a fifth or more of the day's starting Sanity (None: none to reach)."""
        if not self.start_san or self.start_san <= 0:
            return None
        return (int(self.start_san) + 4) // 5


# History also records notes on 'san' (including old treatment records with "unchanged"
# in old_value). Only a pair of different SAN numbers records movement, whatever the writer.
_SAN_CHANGE = ("e.field='san' AND e.old_value <> e.new_value "
               "AND e.old_value <> '' AND e.old_value NOT GLOB '*[^0-9]*' "
               "AND e.new_value <> '' AND e.new_value NOT GLOB '*[^0-9]*'")


def mythos_at(conn, investigator_id: int, event_id: int, current: int) -> int:
    """The first later edit starts at the encounter's score. Keep both sides of
    corrections, including awards withdrawn or reverted after the encounter."""
    row = conn.execute(
        "SELECT old_value FROM campaign_score_history WHERE investigator_id=? AND event_id>? "
        "AND field=? ORDER BY event_id LIMIT 1", (investigator_id, event_id, CTHULHU_MYTHOS)).fetchone()
    return (_int(row[0]) or 0) if row else current


def day_state(conn: sqlite3.Connection, campaign_id: int, investigator_id: int,
              at_event: Optional[int] = None) -> DayState:
    """The participant's day as the campaign's record has it (an internal read: callers have authorized); at_event:
    the day that holds that event (default: the day now). A loss reduced with Luck counts as what is left of it, on
    the day the loss was made, whenever it was reduced."""
    start, end, number = _window(conn, campaign_id, investigator_id, at_event)
    rows = conn.execute(
        "SELECT event_id, kind, old_value, new_value, ref_id, reverted_by_event_id FROM campaign_score_history e "
        f"WHERE campaign_id=? AND investigator_id=? AND {_SAN_CHANGE} AND event_id>? AND event_id<? ORDER BY event_id",
        (int(campaign_id), int(investigator_id), start, end if end is not None else 2 ** 62)).fetchall()
    start_san = _int(rows[0][2]) if rows else None
    if start_san is None:
        inv = repo.get(conn, int(investigator_id))
        start_san = inv.san if inv is not None else None
    lost = back = 0
    for event_id, kind, old, new, ref, reverted in rows:
        o, n = _int(old), _int(new)
        if kind != ek.RESOURCE or reverted is not None or o is None or n is None:
            continue
        if n < o:
            lost += loss_left(conn, event_id)
        elif n > o and ref and not _reduction_gain(conn, ref):     # another gain keyed to a Pulp action
            back += n - o
    return DayState(number, start, start_san, max(0, lost - back))


def day_line(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, lang: str) -> str:
    """'Sanity lost today: 7 · indefinite insanity at 9 (a fifth of 45)' for the sheets and the Console."""
    st = day_state(conn, campaign_id, investigator_id)
    if st.threshold is None:
        return render("s2_day_line_none", lang, day=st.day, lost=st.lost)
    return render("s2_day_line", lang, day=st.day, lost=st.lost, at=st.threshold, start=st.start_san)


@dataclass(frozen=True)
class DayRow:
    name: str
    user_id: str
    san: Optional[int]
    maximum: Optional[int]


def begin_day(conn: sqlite3.Connection, actor_id: object, campaign_id: int) -> Tuple[int, List[DayRow]]:
    """/keeper day: a Keeper or assistant begins the campaign's next game day; every participant's total starts again
    from their Sanity now. Returns the day's number and each active participant's SAN."""
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        svc.require_keeper(actor_id, campaign_id)
        _, number = current_day(conn, campaign_id)
        svc._log(campaign_id, actor_id, GAME_DAY, new=number + 1)
        from cocbot.pulp.runs import new_day
        new_day(conn, campaign_id, actor_id)
        out = []
        for p in svc.active_participants(campaign_id):
            inv = repo.get(conn, p.investigator_id)
            if inv is not None:
                out.append(DayRow(inv.name, p.user_id, inv.san, inv.derived().san_max))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return number + 1, out


# --- the states a loss brings -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Insanity:
    key: str                      # indefinite / temporary / permanent
    label: str
    event_id: int                 # its sanity_insanity event (the Mythos button's key)
    held: bool = False            # the condition was held already (an earlier day's): this crossing set nothing


@dataclass(frozen=True)
class News:
    """What one SAN loss brings, for its post."""
    campaign_id: int
    investigator_id: int
    name: str
    user_id: str
    ruleset: str
    event_id: int                 # the loss's resource event
    loss: int                     # what the loss counts for (after a reduction with Luck, what is left of it)
    san: int                      # SAN after the loss (after a reduction, as if only what is left had been taken)
    state: DayState
    set_now: Tuple[Insanity, ...]
    int_rolled: bool              # its INT roll was made already
    again: Optional[Tuple[str, str]] = None     # (key, label) of an insanity held before this loss
    again_first: bool = False     # this reading logged the extra bout (offered once per loss)
    int_typed: bool = True        # a typed /check INT would be read as its INT roll now (int_due)
    restored: Optional[Insanity] = None
    bout_rolled: bool = False

    @property
    def int_roll(self) -> bool:
        return self.loss >= INT_LOSS

    def insanity(self, key: str) -> Optional[Insanity]:
        return next((i for i in self.set_now if i.key == key), None)

    @property
    def new_insanity(self) -> bool:
        """Whether the loss set an insanity (not one held already)."""
        return any(not i.held and i.key in (INDEFINITE, PERMANENT) for i in self.set_now)


_NOT_WITHDRAWN = (f" AND NOT EXISTS (SELECT 1 FROM campaign_events w WHERE w.kind='{ek.SANITY_WITHDRAWN}' "
                  "AND w.ref_id = campaign_events.event_id)")
# an insanity that arrived with a join (campaign_conditions.carried) is not today's
_NOT_ARRIVED = (" AND NOT EXISTS (SELECT 1 FROM campaign_conditions a WHERE a.carried IS NOT NULL "
                "AND a.condition_id = CAST(campaign_events.old_value AS INTEGER))")


def _insanity_event(conn, campaign_id: int, investigator_id: int, key: str, ref: Optional[int] = None,
                    after: Optional[int] = None, before: Optional[int] = None) -> Optional[Tuple[int, int, str, bool]]:
    """(event, its loss event, label, held already) of the first insanity of this key not withdrawn. One
    that arrived with a join (carried from another campaign) is not one this campaign's losses set, so never found."""
    sql = ("SELECT event_id, ref_id, new_value, old_value FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
           "AND kind=? AND field=?" + _NOT_WITHDRAWN + _NOT_ARRIVED)
    args: list = [int(campaign_id), int(investigator_id), INSANITY, key]
    if ref is not None:
        sql += " AND ref_id=?"
        args.append(int(ref))
    if after is not None:
        sql += " AND event_id>?"
        args.append(int(after))
    if before is not None:
        sql += " AND event_id<?"
        args.append(int(before))
    r = conn.execute(sql + " ORDER BY event_id LIMIT 1", args).fetchone()
    return None if r is None else (int(r[0]), int(r[1] or 0), r[2], r[3] is None)


def _set(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int, key: str, label: str,
         loss_event: int, once_per_key: bool) -> Insanity:
    """The condition (not a second one with this key while one is active, when once_per_key: then it is held already,
    and this sets nothing) and its event (old_value: the condition it set, None when it was held already)."""
    conn = svc.conn
    active = conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND bot_key=? "
                          "AND removed_at IS NULL", (int(campaign_id), int(investigator_id), key)).fetchone()
    cond = None
    if active is None or not once_per_key:
        cond = conn.execute("INSERT INTO campaign_conditions (campaign_id, investigator_id, label, added_by, bot_key) "
                            "VALUES (?, ?, ?, ?, ?)", (int(campaign_id), int(investigator_id), label, str(actor_id),
                                                       key)).lastrowid
    ev = svc._log(campaign_id, actor_id, INSANITY, investigator_id, key, None if cond is None else int(cond), label,
                  ref_id=int(loss_event))
    return Insanity(key, label, ev, held=cond is None)


def assess(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int,
           event_id: Optional[int], lang: str, part_of_bout: bool = False) -> Optional[News]:
    """After a writer logged a SAN change (event_id: its resource event): None unless it is a loss. Sets what the loss
    brings, once: indefinite insanity when it takes the day's total to a fifth of the day's starting Sanity (once a
    day), permanent insanity at 0 (once per loss). Asked again for the same loss, it finds what it set then.
    actor_id: who made the change (the conditions and events are under their name). part_of_bout: the loss is
    part of a bout just rolled (Insane recall's point): no "another bout" line is logged for it."""
    if event_id is None:
        return None
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute("SELECT kind, field, old_value, new_value FROM campaign_events WHERE event_id=? AND "
                         "campaign_id=? AND investigator_id=?", (int(event_id), int(campaign_id),
                                                                 int(investigator_id))).fetchone()
        old, new = (_int(r[2]), _int(r[3])) if r is not None and r[0] == ek.RESOURCE and r[1] == "san" else (None, None)
        p = svc._participant(campaign_id, investigator_id)
        inv = repo.get(conn, int(investigator_id))
        if old is None or new is None or new >= old or p is None or inv is None:
            conn.rollback()
            return None
        ruleset = svc.channel_rules(campaign_id)[1].ruleset
        found, st, left = _judge(svc, actor_id, campaign_id, investigator_id, int(event_id), old, new, lang)
        rolled = int_rolled(conn, campaign_id, investigator_id, event_id)
        source = _encounter(conn, event_id)
        if source:   # The first post already handled any pre-existing insanity.
            again, first = None, False
        else:
            again, first = _bout_again(svc, actor_id, campaign_id, investigator_id, int(event_id), left,
                                       log=not part_of_bout)
        total = left + (loss_left(conn, source) if source else 0)
        typed = int_due(conn, campaign_id, investigator_id) == int(event_id)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return News(int(campaign_id), int(investigator_id), inv.name, str(p.user_id), ruleset, int(event_id), total,
                old - left, st, tuple(found), rolled, again, first, typed)


def _bout_again(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int, event_id: int,
                left: int, log: bool = True) -> Tuple[Optional[Tuple[str, str]], bool]:
    """The insanity (key, label) the participant held before this loss, a bot condition still active (a
    Keeper's own free-text condition does not count), and whether this reading is the first (it logs the extra bout,
    once per loss). (None, False): sane before it, or nothing is left of the loss."""
    conn = svc.conn
    if left <= 0:
        return None, False
    r = conn.execute(
        "SELECT c.bot_key, c.label FROM campaign_conditions c JOIN campaign_events e ON e.kind=? AND "
        "e.old_value = CAST(c.condition_id AS TEXT) WHERE c.campaign_id=? AND c.investigator_id=? AND "
        "c.bot_key IN ('indefinite', 'temporary', 'permanent') AND c.removed_at IS NULL AND e.event_id<? AND IFNULL(e.ref_id, 0)<>? "
        "ORDER BY CASE c.bot_key WHEN 'permanent' THEN 0 WHEN 'indefinite' THEN 1 ELSE 2 END, c.condition_id LIMIT 1",
        (INSANITY, int(campaign_id), int(investigator_id), int(event_id), int(event_id))).fetchone()
    if r is None:
        return None, False
    if conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (BOUT_AGAIN, int(event_id))).fetchone():
        return (str(r[0]), str(r[1])), False
    if not log:
        return (str(r[0]), str(r[1])), False
    svc._log(campaign_id, actor_id, BOUT_AGAIN, investigator_id, str(r[0]), None, str(r[1]), ref_id=int(event_id))
    return (str(r[0]), str(r[1])), True


def _judge(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int, event_id: int, old: int,
           new: int, lang: str) -> Tuple[List[Insanity], DayState, int]:
    """What the loss brings, judged on what it counts for now (after a reduction, what is left of it), on the day it
    was made: indefinite once a day, permanent once per loss reaching 0, set once; found again when asked again."""
    conn = svc.conn
    st = day_state(conn, campaign_id, investigator_id, at_event=event_id)
    _, end, _ = _window(conn, campaign_id, investigator_id, event_id)
    left = loss_left(conn, event_id)
    ll = _label_lang(lang)
    found: List[Insanity] = []
    # indefinite: once a day
    done = _insanity_event(conn, campaign_id, investigator_id, INDEFINITE, after=st.start_event, before=end)
    if done is not None and done[1] == int(event_id):
        if st.threshold is not None and st.lost >= st.threshold:    # a reduction may have taken it under: not said
            found.append(Insanity(INDEFINITE, done[2], done[0], done[3]))
    elif done is None and st.threshold is not None and st.lost >= st.threshold:
        found.append(_set(svc, actor_id, campaign_id, investigator_id, INDEFINITE,
                          render("s2_cond_indefinite", ll), event_id, True))
    # permanent: Sanity reached 0 with this loss (with what is left of it)
    done = _insanity_event(conn, campaign_id, investigator_id, PERMANENT, ref=event_id)
    if done is not None:
        if old - left <= 0 < left:
            found.append(Insanity(PERMANENT, done[2], done[0], done[3]))
    elif old - left <= 0 < left:
        found.append(_set(svc, actor_id, campaign_id, investigator_id, PERMANENT,
                          render("s2_cond_permanent", ll), event_id, True))
    # the temporary insanity of this loss, once its INT roll succeeded (found again on a replay)
    done = _insanity_event(conn, campaign_id, investigator_id, TEMPORARY, ref=event_id)
    if done is not None:
        found.append(Insanity(TEMPORARY, done[2], done[0]))
    return found, st, left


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


def _withdraw(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int, insanity_event: int,
              key: str, label: str, condition: int) -> Withdrawal:
    conn = svc.conn
    conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                 "WHERE condition_id=? AND removed_at IS NULL", (str(actor_id), int(condition)))
    svc._log(campaign_id, actor_id, WITHDRAWN, investigator_id, key, label, None, ref_id=int(insanity_event))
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
            svc._log(campaign_id, actor_id, MYTHOS_BACK, investigator_id, CTHULHU_MYTHOS, cm_now, before,
                     ref_id=int(m[0]))
            from cocbot.campaigns.hardened import undo_source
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
    r = conn.execute("SELECT json_extract(r.sanity_loss_json, '$.event_id') FROM pulp_events pe JOIN rolls r "
                     "ON pe.request_id = 'rs3-sanity-' || r.roll_id WHERE pe.event_id=?", (int(pulp_event_id),)).fetchone()
    return None if r is None or r[0] is None else int(r[0])


def settle_in_tx(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int, event_id: int,
                 raised: bool = False) -> Settled:
    """After a SAN change was reverted or a loss reduced with Luck (inside the caller's transaction), one rule for the
    whole day (docs/PULP.md "Sanity over a day"):

    * a loss made today, reverted or reduced: an INT onset needs five points left across the encounter. An indefinite insanity
      set today goes when today's total is now under today's threshold, a permanent one set today when Sanity is
      above 0 again (whichever of today's losses was touched); a condition the Keeper already removed is left as it is;
    * a change of an earlier day (for a reduction's give-back, the day of its loss) changes no insanity
      and announces none: earlier is that day's number, for the post to say the Keeper corrects those marks;
    * raised (a gain reverted): the crossing a loss makes is judged again, on the day the total rose;
    * whatever was withdrawn on the way, Sanity left at 0 holds Permanently insane (set when not held).
    Every bot insanity the hero still holds is listed (held), for the post to say so."""
    conn = svc.conn
    today = _start_point(conn, campaign_id, investigator_id)
    out: List[Withdrawal] = []
    set_now: List[Insanity] = []
    restored_loss = None
    earlier: Optional[int] = None
    p = svc._participant(campaign_id, investigator_id)
    if raised:
        r = conn.execute("SELECT ref_id FROM campaign_events WHERE event_id=?", (int(event_id),)).fetchone()
        loss = _loss_of_give_back(conn, r[0] if r is not None else None)
        if loss is not None and loss <= today:
            earlier = _window(conn, campaign_id, investigator_id, loss)[2]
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
    p = svc._participant(campaign_id, investigator_id)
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
                   svc.channel_rules(campaign_id)[1].ruleset == "pulp", restored_loss)


def rejudge(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int, event_id: int,
            lang: str) -> Tuple[Settled, Optional[News]]:
    """A loss reduced with Luck: the day settled (settle_in_tx), then the loss is judged again (its post)."""
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        out = settle_in_tx(svc, actor_id, campaign_id, investigator_id, event_id)
        # Compare after withdrawing any Mythos gain tied to an insanity the reduction undid.
        from cocbot.campaigns.hardened import undo_source
        undo_source(svc, campaign_id, investigator_id, actor_id, event_id, reduced=True)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return out, assess(conn, actor_id, campaign_id, investigator_id, event_id, lang)


def _encounter(conn, event_id: int) -> int:
    row = conn.execute("SELECT belief_source FROM campaign_events WHERE event_id=?", (event_id,)).fetchone()
    return int(row[0] or 0) if row else 0


def _source(conn, event_id: int) -> int:
    return _encounter(conn, event_id) or int(event_id)


# A decision belongs to its encounter even after a deduction is undone and charged again.
# Only the standing deduction counts toward the amount or owns a pending INT button.
SHOCK_IDS = "SELECT :first UNION ALL SELECT event_id FROM campaign_events WHERE belief_source=:first"


def shock_loss(conn, event_id: int) -> int:
    """Two lines for first-hand belief count separately for the day, together for one INT roll."""
    return sum(loss_left(conn, ev) for ev in set(shock_events(conn, event_id)))


def shock_events(conn, event_id: int) -> Tuple[int, int]:
    """The encounter and belief lines, or the same event twice. One horror has one set of buttons."""
    first = _source(conn, event_id)
    row = conn.execute(f"SELECT event_id FROM campaign_events WHERE belief_source=? AND kind='{ek.RESOURCE}' "
                       "AND reverted_by_event_id IS NULL", (first,)).fetchone()
    return first, int(row[0]) if row else first


def int_rolled(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, event_id: int) -> bool:
    return conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=:cid AND investigator_id=:iid "
                        f"AND kind=:kind AND ref_id IN ({SHOCK_IDS})",
                        dict(cid=campaign_id, iid=investigator_id, kind=INT_ROLL,
                             first=_source(conn, event_id))).fetchone() is not None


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


def check_int(conn: sqlite3.Connection, user_id: object, news: News, keeper: bool = False) -> None:
    """Refusals of "Roll INT" before anything is rolled: the loss's player only, once per loss, while they play.
    keeper: a Keeper or assistant of the campaign presses it for the player (the caller checked
    the role; the roll is still the investigator's)."""
    if not keeper and str(user_id) != news.user_id:
        raise InvalidState(Msg("s2_int_not_yours", name=news.name))
    from cocbot.campaigns.standing import require       # an ended campaign, a hero gone
    require(conn, news.campaign_id, news.investigator_id)
    if int_rolled(conn, news.campaign_id, news.investigator_id, news.event_id):
        raise InvalidState(Msg("s2_int_done", name=news.name))
    if _reverted(conn, news.event_id):
        raise InvalidState(Msg("s2_int_reverted", name=news.name))
    if shock_events(conn, news.event_id)[1] != news.event_id:
        raise InvalidState(Msg("fx17c3_use_combined"))
    left = shock_loss(conn, news.event_id)
    if left < INT_LOSS:
        raise InvalidState(Msg("s2_int_reduced", name=news.name, loss=left))
    p = CampaignService(conn)._participant(news.campaign_id, news.investigator_id)
    if p is None or p.status != "active":
        raise InvalidState(Msg("rs3_left", name=news.name))
    from cocbot.campaigns.records import resource_value      # Sanity 0 now: no INT roll
    san = resource_value(CampaignService(conn)._view(p), "san")
    if san is not None and int(san) <= 0:
        raise InvalidState(Msg("cs_s_int_at_zero_now", name=news.name))


@dataclass(frozen=True)
class IntResult:
    success: bool
    roll_id: int
    hours: Optional[int]
    insanity: Optional[Insanity]


def int_result(conn: sqlite3.Connection, user_id: object, news: News, roll_id: int, success: bool,
               lang: str, keeper: bool = False) -> IntResult:
    """The INT roll's result read for the player, once per loss: a failure, no insanity; a success, temporarily
    insane for 1D10 hours (rolled here) and the condition set."""
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        check_int(conn, user_id, news, keeper)
        svc._log(news.campaign_id, user_id, INT_ROLL, news.investigator_id, "int", None,
                 f"#{int(roll_id)} {'success' if success else 'failure'}", ref_id=news.event_id)
        # A typed check or either linked post answers the whole encounter.
        # The enclosing button transaction finishes its own question.
        conn.execute(
            "UPDATE questions SET status='answered', answer='roll', answered_by=:actor, "
            "ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE kind='int' AND status='open' "
            "AND campaign_id=:cid AND investigator_id=:iid AND question_id<>:pressed "
            f"AND event_id IN ({SHOCK_IDS})",
            dict(actor=str(user_id), cid=news.campaign_id, iid=news.investigator_id,
                 pressed=getattr(conn, "answering_id", 0), first=_source(conn, news.event_id)))
        hours = insanity = None
        if success:
            hours = dice.roll_dice(1, 10)[0]
            insanity = _set(svc, user_id, news.campaign_id, news.investigator_id, TEMPORARY,
                            render("s2_cond_temporary", _label_lang(lang), hours=hours), news.event_id, False)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return IntResult(bool(success), int(roll_id), hours, insanity)


# --- the INT roll follows its final result ------------------------------------------------------


def int_record(conn: sqlite3.Connection, roll) -> Optional[Tuple[int, int, int, int, bool]]:
    """(INT_ROLL line, campaign, investigator, loss event, success as read) of the loss's INT roll this roll stands for
    (itself, or the roll it pushes); None: not such a roll. success is True also once Luck or a push made it one."""
    if roll is None or getattr(roll, "campaign_id", None) is None:
        return None
    from cocbot.pulp.roll_talents import chain
    rid = chain(conn, roll.id)[0]
    r = conn.execute("SELECT event_id, campaign_id, investigator_id, ref_id, new_value FROM campaign_events WHERE kind=? "
                     "AND new_value LIKE ? ORDER BY event_id LIMIT 1", (INT_ROLL, f"#{int(rid)} %")).fetchone()
    if r is None:
        return None
    after = conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (INT_LUCK, int(r[0]))).fetchone()
    return int(r[0]), int(r[1]), int(r[2]), int(r[3]), str(r[4]).endswith("success") or after is not None


def sanity_moved(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, after_event: int,
                 loss_event: int) -> bool:
    """Whether the investigator's Sanity or insanity changed after after_event otherwise than by
    the loss loss_event itself: any later line on Sanity (a change, a revert, a Mythos gain's), an insanity set for
    another loss or taken back, a Mythos gain, or a Keeper adding or removing an insanity the bot names. The insanity
    this loss set (its day's, its INT roll's) does not count."""
    keys = (INDEFINITE, TEMPORARY, PERMANENT)
    # not the loss itself: a line that changed no number (a note such as a fumble's or an augmentation's,
    # or a loss halved to nothing), a line repeating the loss's own numbers, the Sanity a Luck reduction of this loss
    # gave back, and the withdrawal of an insanity this loss set (the caller already refuses once what is left is
    # under 5)
    own = conn.execute("SELECT old_value, new_value FROM campaign_events WHERE event_id=?", (int(loss_event),)).fetchone()
    red = _reduction_of(conn, loss_event)
    r = conn.execute(
        "SELECT 1 FROM campaign_score_history e WHERE e.campaign_id=? AND e.investigator_id=? AND e.event_id>? AND ("
        f"({_SAN_CHANGE} "
        "AND NOT (e.old_value IS ? AND e.new_value IS ?) "
        f"AND NOT (e.kind='{ek.RESOURCE}' AND e.ref_id IS NOT NULL AND e.ref_id IS ?)) "
        "OR (e.kind=? AND COALESCE(e.ref_id, -1)<>?) OR e.kind=? OR "
        "(e.kind=? AND COALESCE(e.ref_id, -1) NOT IN (SELECT i.event_id FROM campaign_events i WHERE i.kind=? "
        "AND i.ref_id=?)) OR "
        f"(e.kind IN ('{ek.CONDITION_ADD}', '{ek.CONDITION_REMOVE}') AND e.ref_id IN (SELECT condition_id FROM "
        "campaign_conditions WHERE bot_key IN (?, ?, ?)))) LIMIT 1",
        (int(campaign_id), int(investigator_id), int(after_event),
         None if own is None else own[0], None if own is None else own[1], None if red is None else int(red[0]),
         INSANITY, int(loss_event), MYTHOS, WITHDRAWN, INSANITY, int(loss_event), *keys)).fetchone()
    return r is not None


def int_later(conn: sqlite3.Connection, roll) -> Optional[str]:
    """Why Luck or a push can no longer change an INT roll of a loss (a message code; None: nothing
    here stops it), as for the other rolls the bot judges: once its loss was reverted or reduced below 5, or a later
    change to that investigator's Sanity or insanity stands (sanity_moved), its result stands. A
    success too (its temporary insanity may have been taken back with the loss)."""
    rec = int_record(conn, roll)
    if rec is None:
        return None
    ev, cid, iid, loss, _ = rec
    if _reverted(conn, loss) or shock_loss(conn, loss) < INT_LOSS:
        return "b16s_int_later"
    return "b16s_int_later" if sanity_moved(conn, cid, iid, ev, loss) else None


def int_resettle(conn: sqlite3.Connection, roll, actor_id: object, lang: str) -> Optional[Tuple[int, IntResult]]:
    """Luck or a push made the loss's failed INT roll a success: temporarily insane for 1D10 hours, as
    a success at once would have been, once (INT_LUCK). Inside the caller's transaction. Returns (the loss event, the
    reading); None: nothing to settle."""
    if roll is None or not outcome(roll).regular_passed:
        return None
    rec = int_record(conn, roll)
    if rec is None or rec[4] or int_later(conn, roll) is not None:
        return None
    ev, cid, iid, loss, _ = rec
    svc = CampaignService(conn)
    svc._log(cid, actor_id, INT_LUCK, iid, "int", None, f"#{int(roll.id)} success", ref_id=ev)
    hours = dice.roll_dice(1, 10)[0]
    insanity = _set(svc, actor_id, cid, iid, TEMPORARY, render("s2_cond_temporary", _label_lang(lang), hours=hours),
                    loss, False)
    return loss, IntResult(True, int(roll.id), hours, insanity)


def int_reading(conn: sqlite3.Connection, roll) -> Optional[Tuple[int, IntResult]]:
    """(the loss event, the reading) of the loss's INT roll this roll was read as, rebuilt from what
    was written (for the post of a typed INT check); None: not such a roll."""
    rec = int_record(conn, roll)
    if rec is None:
        return None
    ev, cid, iid, loss, success = rec
    if not success:
        return loss, IntResult(False, int(roll.id), None, None)
    r = conn.execute("SELECT event_id, field, old_value, new_value FROM campaign_events WHERE campaign_id=? AND kind=? "
                     "AND investigator_id=? AND field=? AND ref_id=? AND event_id>? ORDER BY event_id LIMIT 1",
                     (cid, INSANITY, iid, TEMPORARY, loss, ev)).fetchone()
    if r is None:
        return loss, IntResult(True, int(roll.id), None, None)
    m = _re.search(r"[0-9]+", str(r[3] or ""))
    return loss, IntResult(True, int(roll.id), int(m.group(0)) if m else None,
                           Insanity(TEMPORARY, str(r[3]), int(r[0]), held=r[2] is None))


def int_due(conn: sqlite3.Connection, campaign_id: int, investigator_id: int) -> Optional[int]:
    """The loss whose INT roll is due now, for a typed INT check: the investigator's newest Sanity line
    in the campaign, not reverted, a loss of 5 or more (what is left of it) whose INT roll was not made, with Sanity
    above 0. Only on the game day of the loss (no /keeper day since), and with no later change to
    that investigator's Sanity or insanity (sanity_moved). The Sanity a Luck reduction gave back is not
    the newest line (it belongs to its loss). None: none."""
    rows = conn.execute("SELECT event_id, ref_id FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
                        f"AND kind='{ek.RESOURCE}' AND field='san' AND reverted_by_event_id IS NULL ORDER BY event_id DESC",
                        (int(campaign_id), int(investigator_id))).fetchall()
    # the Sanity a Luck reduction gave back belongs to its loss, so it is not the newest line
    r = next((x for x in rows if not _reduction_gain(conn, x[1])), None)
    if r is None:
        return None
    ev = int(r[0])
    if ev <= current_day(conn, campaign_id)[0]:         # a game day began since the loss
        return None
    if shock_loss(conn, ev) < INT_LOSS or int_rolled(conn, campaign_id, investigator_id, ev):
        return None
    if sanity_moved(conn, campaign_id, investigator_id, ev, ev):
        return None
    return ev


def typed_as_int(typed: Optional[str]) -> bool:
    """The check was typed as INT itself (`INT`, `intelligence`, `智力`), not as a named roll on it
    (Idea, Keeper Rulebook pp. 90, 199-200) or anything else."""
    from cocbot.characters.check_target import named_roll_for
    text = str(typed or "").strip()
    return bool(text) and named_roll_for(text) == "" and text.lower() in ("int", "intelligence", "智力")


def judge_typed_int(conn: sqlite3.Connection, roll, lang: str, typed: Optional[str] = None) -> Optional["News"]:
    """An ordinary INT check (`/check INT`) by a participant whose loss's INT roll is due (int_due) is
    that roll, read once as Roll INT reads it (int_result). Returns the loss's News when it was read.
    Only a check typed as INT itself (typed_as_int: never Idea), never a combined roll; the caller leaves out a party
    prompt's roll (never read: its post says so)."""
    if (getattr(roll, "subject_kind", None) != "characteristic" or (getattr(roll, "subject_key", None) or "").upper()
            != "INT" or getattr(roll, "luck_scope", None) != "campaign" or roll.campaign_id is None
            or roll.investigator_id is None or not typed_as_int(typed)
            or getattr(roll, "combined", None) is not None or int_record(conn, roll) is not None):
        return None
    loss = int_due(conn, roll.campaign_id, roll.investigator_id)
    if loss is None:
        return None
    news = assess(conn, roll.user_id, roll.campaign_id, roll.investigator_id, loss, lang)
    if news is None or not news.int_roll or news.int_rolled:
        return None
    try:
        int_result(conn, roll.user_id, news, roll.id, outcome(roll).regular_passed, lang)
    except CharacterError:
        return None
    return news


# --- the Mythos --------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class MythosResult:
    name: str
    gain: int
    first: bool
    cm_old: int
    cm_new: int
    max_old: int
    max_new: int
    san_old: Optional[int]
    san_new: Optional[int]
    permanent: bool = False       # the lowered maximum took Sanity to 0, and Permanently insane was set
    pulp: bool = False


def mythos(conn: sqlite3.Connection, actor_id: object, campaign_id: int, insanity_event: int) -> MythosResult:
    """"The Mythos caused it", pressed by a Keeper or assistant: once per insanity."""
    svc = CampaignService(conn)
    permanent = False
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if svc.role_of(campaign_id, actor_id) not in KEEPER_ROLES:
            raise InvalidState(Msg("nt_keeper_only"))
        r = conn.execute("SELECT investigator_id FROM campaign_events WHERE event_id=? AND campaign_id=? AND kind=?",
                         (int(insanity_event), int(campaign_id), INSANITY)).fetchone()
        if r is None:
            raise NotFound(Msg("event_not_found"))
        iid = int(r[0])
        from cocbot.campaigns.standing import require   # an ended campaign, a hero gone
        require(conn, campaign_id, iid)
        inv = svc.entry(actor_id, campaign_id, iid).investigator      # still an active participant
        if conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                        (WITHDRAWN, int(insanity_event))).fetchone() is not None:
            raise InvalidState(Msg("s2_mythos_withdrawn", name=inv.name))
        if conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                        (MYTHOS, int(insanity_event))).fetchone() is not None:
            raise InvalidState(Msg("s2_mythos_done", name=inv.name))
        why = insanity_refusal(conn, int(insanity_event), inv.name)     # its loss and its insanity stand
        if why is not None:
            raise InvalidState(why)
        if same_loss_gain(conn, int(insanity_event)):       # one horror, one Mythos gain
            raise InvalidState(Msg("sw_s_mythos_same_loss", name=inv.name))
        before = conn.execute("SELECT COUNT(*) FROM campaign_events m WHERE m.kind=? AND m.investigator_id=? AND NOT "
                              "EXISTS (SELECT 1 FROM campaign_events b WHERE b.kind=? AND b.ref_id=m.event_id)",
                              (MYTHOS, iid, MYTHOS_BACK)).fetchone()[0]
        gain = MYTHOS_FIRST if not before else MYTHOS_LATER
        cm_old = int(inv.skills.get(CTHULHU_MYTHOS, 0) or 0)
        cm_new = min(99, cm_old + gain)
        max_old, san_old = inv.derived().san_max, inv.san
        touch(conn, iid)
        repo.set_skill(conn, iid, CTHULHU_MYTHOS, cm_new)
        gain_event = svc._log(campaign_id, actor_id, MYTHOS, iid, CTHULHU_MYTHOS, cm_old, cm_new,
                              ref_id=int(insanity_event))
        fresh = repo.get(conn, iid)
        max_new = fresh.derived().san_max
        if fresh.san_current is not None and max_new is not None and int(fresh.san_current) > max_new:
            svc._set_value(campaign_id, iid, "san", max_new, actor_id, source=gain_event)
            lowered = svc._log(campaign_id, actor_id, MYTHOS_SAN, iid, "san", fresh.san_current, max_new,
                               ref_id=int(insanity_event))
            fresh = repo.get(conn, iid)
            if fresh.san is not None and int(fresh.san) <= 0:        # Sanity 0 means permanent here too
                permanent = not _set(svc, actor_id, campaign_id, iid, PERMANENT, render("s2_cond_permanent", "en"),
                                     int(lowered), True).held
        from cocbot.campaigns import hardened as H          # Cthulhu Mythos now above Sanity
        H.check(svc, campaign_id, iid, actor_id, source=gain_event)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return MythosResult(inv.name, gain, not before, cm_old, cm_new, int(max_old), int(max_new), san_old, fresh.san,
                        permanent, svc.channel_rules(campaign_id)[1].ruleset == "pulp")


def same_loss_gain(conn: sqlite3.Connection, insanity_event: int) -> bool:
    """A Mythos gain (not given back) was made already for another insanity the same loss brought (the
    indefinite insanity and the INT roll's temporary one of one loss): one horror is one episode (Keeper Rulebook
    p. 164), so pressing either button settles both."""
    r = conn.execute("SELECT ref_id FROM campaign_events WHERE event_id=? AND kind=?",
                     (int(insanity_event), INSANITY)).fetchone()
    if r is None or r[0] is None:
        return False
    return conn.execute(
        "SELECT 1 FROM campaign_events m JOIN campaign_events i ON i.event_id=m.ref_id "
        f"WHERE m.kind=:gain AND i.kind=:ins AND i.ref_id IN ({SHOCK_IDS}) AND i.event_id<>:event "
        "AND NOT EXISTS (SELECT 1 FROM campaign_events b WHERE b.kind=:back AND b.ref_id=m.event_id)",
        dict(gain=MYTHOS, ins=INSANITY, first=_source(conn, r[0]), event=insanity_event,
             back=MYTHOS_BACK)).fetchone() is not None


# --- a loss post's buttons die with their loss -----------------------------------------------------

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


def insanity_refusal(conn: sqlite3.Connection, insanity_event: int, name: str) -> Optional[Msg]:
    """Why a button kept for one insanity (The Mythos caused it, the bout after an INT roll's success) no longer acts:
    the loss that brought it was reverted, or the hero no longer holds it (removed by hand or withdrawn). None: it
    stands."""
    r = conn.execute("SELECT ref_id, old_value FROM campaign_events WHERE event_id=? AND kind=?",
                     (int(insanity_event), INSANITY)).fetchone()
    if r is None:
        return Msg("event_not_found")
    if r[0] is not None and _reverted(conn, int(r[0])) and shock_loss(conn, int(r[0])) == 0:
        return Msg("fx_y_mythos_reverted", name=name)
    gone = conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (WITHDRAWN, int(insanity_event)))
    if gone.fetchone() is not None:
        return Msg("fx_y_mythos_gone", name=name)
    cond = _int(r[1])
    if cond is not None and conn.execute("SELECT 1 FROM campaign_conditions WHERE condition_id=? AND removed_at IS NULL",
                                         (cond,)).fetchone() is None:
        return Msg("fx_y_mythos_gone", name=name)
    return None


def mythos_zero(conn: sqlite3.Connection, investigator_id: int, line: int = 0) -> bool:
    """Whether a Mythos gain from History line "line" on (or that line's own Permanently insane) lowered Maximum Sanity so that Sanity reached 0 and the
    Permanently insane it set is still held (no revert undoes that gain: the way out is by hand)."""
    return conn.execute(
        "SELECT 1 FROM campaign_events p JOIN campaign_events s ON s.event_id = p.ref_id AND s.kind=? "
        "JOIN campaign_conditions c ON CAST(c.condition_id AS TEXT) = p.old_value AND c.removed_at IS NULL "
        "WHERE p.kind=? AND p.investigator_id=? AND p.field=? AND (s.event_id>=? OR p.event_id=?)",
        (MYTHOS_SAN, INSANITY, int(investigator_id), PERMANENT, int(line), int(line))).fetchone() is not None


def bout_refusal(conn: sqlite3.Connection, news: "News", insanity_event: Optional[int] = None) -> Optional[Msg]:
    """Why a loss post's bout buttons no longer act (loss_bout_refusal for the post's loss). None: they act."""
    return loss_bout_refusal(conn, news.campaign_id, news.investigator_id, news.event_id, news.name, insanity_event)


def loss_bout_refusal(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, loss_event: int, name: str,
                      insanity_event: Optional[int] = None) -> Optional[Msg]:
    """Why a bout button kept for one loss (or for the reverted change that set an insanity again) no longer acts, read
    from the present state: the loss was reverted or nothing is left of it; a bout was rolled for it already
    (one horror, one bout, whichever post carried the buttons); or the hero holds no insanity from that loss at the
    press, nor one held before it (the "already insane" bout). None: they act."""
    from cocbot.campaigns.sanity_bouts import bout_rolled
    from cocbot.campaigns.standing import refusal       # an ended campaign, a hero gone
    closed = refusal(conn, campaign_id, investigator_id)
    if closed is not None:
        return closed
    r = conn.execute("SELECT old_value, new_value FROM campaign_events WHERE event_id=?", (int(loss_event),)).fetchone()
    is_loss = r is not None and r[0] is not None and r[1] is not None and (_int(r[1]) or 0) < (_int(r[0]) or 0)
    if is_loss and shock_loss(conn, loss_event) <= 0:
        return Msg("fx_y_bout_reverted", name=name)
    if bout_rolled(conn, loss_event):
        return Msg("fx13s_bout_rolled", name=name)
    if conn.execute(                                    # an insanity from this loss, or one held before it, still held
            "SELECT 1 FROM campaign_conditions c JOIN campaign_events e ON e.kind=? AND e.old_value = "
            "CAST(c.condition_id AS TEXT) WHERE c.campaign_id=? AND c.investigator_id=? AND c.removed_at IS NULL AND "
            "c.bot_key IN ('indefinite', 'temporary', 'permanent') AND (IFNULL(e.ref_id, 0)=? OR e.event_id<?)",
            (INSANITY, int(campaign_id), int(investigator_id), int(loss_event), int(loss_event))).fetchone() is None:
        return Msg("fx_y_bout_gone" if insanity_event is not None else "fx2_bout_not_insane", name=name)
    return None


def gain_refusal(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: int, name: str) -> Optional[Msg]:
    """Why no Sanity gain is written for a participant: they hold the bot's Permanently insane mark (both
    rulesets: incurable, Keeper Rulebook pp. 156, 164, 167; Pulp Cthulhu p. 74 leaves a return to the Keeper). The one
    question every writer that raises current Sanity asks. A Keeper brings the hero back by removing the mark on the
    Console; gains work again then. A revert of a loss and Pulp's Reduce with Luck are corrections, not gains: they do
    not ask. None: the gain may be written. campaign_id None, an investigator in no campaign: the marks it
    carries are the ones in force (carried.in_force); a Keeper lifts the mark in a campaign."""
    if campaign_id is None:
        from cocbot.campaigns.carried import in_force
        camp, marks = in_force(conn, investigator_id)
        if camp is not None:
            return gain_refusal(conn, camp, investigator_id, name)
        if not any(m.bot_key == PERMANENT for m in marks):
            return None
        return Msg("fx14m_gain_refused_carried", name=name)
    if conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND bot_key=? AND "
                    "removed_at IS NULL", (int(campaign_id), int(investigator_id), PERMANENT)).fetchone() is None:
        return None
    return Msg("b14s_gain_refused", name=name)


def latest_san_event(conn: sqlite3.Connection, campaign_id: int, investigator_id: int) -> Optional[int]:
    """The latest SAN resource event of a participant (for a writer that does not hand back its event's id)."""
    r = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
                     f"AND kind='{ek.RESOURCE}' AND field='san'", (int(campaign_id), int(investigator_id))).fetchone()
    return None if r is None or r[0] is None else int(r[0])


def pulp_san_event(conn: sqlite3.Connection, pulp_event_id: Optional[int]) -> Optional[int]:
    """The SAN resource event a Pulp action wrote (its ref_id is the action's pulp_events row)."""
    if pulp_event_id is None:
        return None
    r = conn.execute(f"SELECT event_id FROM campaign_events WHERE kind='{ek.RESOURCE}' AND field='san' AND ref_id=?",
                     (int(pulp_event_id),)).fetchone()
    return None if r is None else int(r[0])


__all__ = ["BOUT_AGAIN", "DayRow", "DayState", "INDEFINITE", "INT_LOSS", "IntResult", "Insanity", "MythosResult", "News",
           "PERMANENT", "Settled", "StillHeld", "TEMPORARY", "Withdrawal", "assess", "loss_left", "reduced_to", "rejudge",
           "settle_in_tx", "begin_day", "bout_refusal", "gain_refusal", "loss_bout_refusal", "insanity_refusal", "check_int", "current_day", "day_line", "day_state",
           "int_result", "int_rolled", "latest_san_event", "INT_LUCK", "int_due", "int_later", "int_reading", "int_record", "int_resettle",
           "judge_typed_int", "mythos", "pulp_san_event"]
