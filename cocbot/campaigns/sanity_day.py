"""Track Sanity over a game day and assess each loss (docs/PULP.md, "Sanity over a day").

The later of the campaign's day marker and the investigator's join starts their day.
Read the starting score and losses from History, counting a reduced loss on its original day.
A belief cost and its encounter count separately for the day but share one INT decision.

Assess the loss, record new conditions and offer a repeat bout for a prior insanity.
The same day and encounter readers serve INT rolls, Mythos awards and corrections.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot import event_kinds as ek
from cocbot.db import history
from engine.storage.one_tx import one_tx
from cocbot.campaigns.carried import in_force
from cocbot.campaigns.service import CampaignService
from cocbot.db import repo_investigators as repo
from cocbot.event_kinds import (
    GAME_DAY,
    SANITY_BOUT_AGAIN as BOUT_AGAIN,
    SANITY_INSANITY as INSANITY,
    SANITY_INT as INT_ROLL,
    SANITY_MYTHOS as MYTHOS,
    SANITY_WITHDRAWN as WITHDRAWN,
)
from engine.text.i18n import Msg, render
from cocbot.pulp.runs import new_day

INDEFINITE, TEMPORARY, PERMANENT = "indefinite", "temporary", "permanent"
INT_LOSS = 5                    # one loss of 5 or more calls for an INT roll (Keeper Rulebook p. 155)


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
    r = conn.execute("SELECT pe.event_id, pe.detail_json FROM coc_sanity_losses r JOIN pulp_events pe "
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


def day_state(conn: sqlite3.Connection, campaign_id: int, investigator_id: int,
              at_event: Optional[int] = None) -> DayState:
    """The participant's day as the campaign's record has it (an internal read: callers have authorized); at_event:
    the day that holds that event (default: the day now). A loss reduced with Luck counts as what is left of it, on
    the day the loss was made, whenever it was reduced."""
    start, end, number = _window(conn, campaign_id, investigator_id, at_event)
    return _read_day(conn, campaign_id, investigator_id, start, end, number)


def _read_day(conn, campaign_id, investigator_id, start, end, number):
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


def first_count(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, before: int) -> Optional[DayState]:
    """The participant's Sanity over this whole game day up to event ``before``, across returns: read from the
    campaign's day marker, not from the latest join (its start_san is the first Sanity recorded today, its lost what
    was lost since). None when there is no day marker or no Sanity change recorded since it: no start is known."""
    day_event, number = current_day(conn, campaign_id)
    if not day_event or not conn.execute(
            f"SELECT 1 FROM campaign_score_history e WHERE campaign_id=? AND investigator_id=? AND {_SAN_CHANGE} "
            "AND event_id>? AND event_id<?", (int(campaign_id), int(investigator_id), day_event, int(before))).fetchone():
        return None
    return _read_day(conn, campaign_id, investigator_id, day_event, int(before), number)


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
    with one_tx(conn):
        svc.require_keeper(actor_id, campaign_id)
        _, number = current_day(conn, campaign_id)
        svc.log_event(campaign_id, actor_id, GAME_DAY, new=number + 1)
        new_day(conn, campaign_id, actor_id)
        out = []
        for p in svc.active_participants(campaign_id):
            inv = repo.get(conn, p.investigator_id)
            if inv is not None:
                out.append(DayRow(inv.name, p.user_id, inv.san, inv.derived().san_max))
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
    ev = svc.log_event(campaign_id, actor_id, INSANITY, investigator_id, key, None if cond is None else int(cond), label,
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
    with one_tx(conn):
        r = conn.execute("SELECT kind, field, old_value, new_value FROM campaign_events WHERE event_id=? AND "
                         "campaign_id=? AND investigator_id=?", (int(event_id), int(campaign_id),
                                                                 int(investigator_id))).fetchone()
        old, new = (_int(r[2]), _int(r[3])) if r is not None and r[0] == ek.RESOURCE and r[1] == "san" else (None, None)
        p = svc.participant(campaign_id, investigator_id)
        inv = repo.get(conn, int(investigator_id))
        if old is None or new is None or new >= old or p is None or inv is None:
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
    svc.log_event(campaign_id, actor_id, BOUT_AGAIN, investigator_id, str(r[0]), None, str(r[1]), ref_id=int(event_id))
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


def _encounter(conn, event_id: int) -> int:
    row = conn.execute("SELECT belief_source FROM campaign_events WHERE event_id=?", (event_id,)).fetchone()
    return int(row[0] or 0) if row else 0


def _source(conn, event_id: int) -> int:
    return _encounter(conn, event_id) or int(event_id)


# A decision belongs to its encounter even after a deduction is undone and charged again.
# Only the standing deduction counts toward the amount or owns a pending INT button.
SHOCK_IDS = ("SELECT :first UNION ALL SELECT event_id FROM event_notes "
             "WHERE key='belief_source' AND value=:first")


def shock_loss(conn, event_id: int) -> int:
    """Two lines for first-hand belief count separately for the day, together for one INT roll."""
    return sum(loss_left(conn, ev) for ev in set(shock_events(conn, event_id)))


def shock_events(conn, event_id: int) -> Tuple[int, int]:
    """The encounter and belief lines, or the same event twice. One horror has one set of buttons."""
    first = _source(conn, event_id)
    row = conn.execute(f"SELECT event_id {history.BY_BELIEF} AND kind='{ek.RESOURCE}' ORDER BY event_id LIMIT 1", (first,)).fetchone()
    return first, int(row[0]) if row else first


def int_rolled(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, event_id: int) -> bool:
    return conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=:cid AND investigator_id=:iid "
                        f"AND kind=:kind AND ref_id IN ({SHOCK_IDS})",
                        dict(cid=campaign_id, iid=investigator_id, kind=INT_ROLL,
                             first=_source(conn, event_id))).fetchone() is not None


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


def gain_refusal(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: int, name: str) -> Optional[Msg]:
    """Why no Sanity gain is written for a participant: they hold the bot's Permanently insane mark (both
    rulesets: incurable, Keeper Rulebook pp. 156, 164, 167; Pulp Cthulhu p. 74 leaves a return to the Keeper). The one
    question every writer that raises current Sanity asks. A Keeper brings the hero back by removing the mark on the
    Console; gains work again then. A revert of a loss and Pulp's Reduce with Luck are corrections, not gains: they do
    not ask. None: the gain may be written. campaign_id None, an investigator in no campaign: the marks it
    carries are the ones in force (carried.in_force); a Keeper lifts the mark in a campaign."""
    if campaign_id is None:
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


__all__ = [
    "DayRow", "DayState", "INDEFINITE", "INT_LOSS", "Insanity", "News", "PERMANENT", "TEMPORARY",
    "assess", "loss_left", "reduced_to", "begin_day", "gain_refusal", "current_day", "day_line", "day_state",
    "int_rolled", "latest_san_event", "int_due", "pulp_san_event",
]
