"""Lane S2: Sanity over a game day (docs/PULP.md "Sanity over a day"; Keeper Rulebook pp. 155-156, 164).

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
from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
from cocbot.characters.service import InvalidState, NotFound, touch
from cocbot.db import repo_investigators as repo
from cocbot.i18n import Msg, render
from cocbot.mechanics import dice

GAME_DAY, INSANITY, INT_ROLL = "game_day", "sanity_insanity", "sanity_int"
MYTHOS, MYTHOS_SAN = "sanity_mythos", "sanity_mythos_san"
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


def _start_point(conn: sqlite3.Connection, campaign_id: int, investigator_id: int) -> int:
    day_event, _ = current_day(conn, campaign_id)
    r = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
                     "AND kind='join'", (int(campaign_id), int(investigator_id))).fetchone()
    return max(day_event, int(r[0] or 0))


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


def day_state(conn: sqlite3.Connection, campaign_id: int, investigator_id: int) -> DayState:
    """The participant's day as the campaign's record has it (an internal read: callers have authorized)."""
    _, number = current_day(conn, campaign_id)
    start = _start_point(conn, campaign_id, investigator_id)
    rows = conn.execute(
        "SELECT kind, old_value, new_value, ref_id, reverted_by_event_id FROM campaign_events WHERE campaign_id=? "
        "AND investigator_id=? AND field='san' AND event_id>? ORDER BY event_id",
        (int(campaign_id), int(investigator_id), start)).fetchall()
    start_san = _int(rows[0][1]) if rows else None
    if start_san is None:
        inv = repo.get(conn, int(investigator_id))
        start_san = inv.san if inv is not None else None
    lost = back = 0
    for kind, old, new, ref, reverted in rows:
        o, n = _int(old), _int(new)
        if kind != "resource" or reverted is not None or o is None or n is None:
            continue
        if n < o:
            lost += o - n
        elif n > o and ref:               # a loss reduced with Luck afterwards (its pulp_events row)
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


@dataclass(frozen=True)
class News:
    """What one SAN loss brings, for its post."""
    campaign_id: int
    investigator_id: int
    name: str
    user_id: str
    ruleset: str
    event_id: int                 # the loss's resource event
    loss: int
    san: int                      # SAN after the loss
    state: DayState
    set_now: Tuple[Insanity, ...]
    int_rolled: bool              # its INT roll was made already

    @property
    def int_roll(self) -> bool:
        return self.loss >= INT_LOSS

    def insanity(self, key: str) -> Optional[Insanity]:
        return next((i for i in self.set_now if i.key == key), None)


def _insanity_event(conn, campaign_id: int, investigator_id: int, key: str, ref: Optional[int] = None,
                    after: Optional[int] = None) -> Optional[Tuple[int, int, str]]:
    sql = ("SELECT event_id, ref_id, new_value FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
           "AND kind=? AND field=?")
    args: list = [int(campaign_id), int(investigator_id), INSANITY, key]
    if ref is not None:
        sql += " AND ref_id=?"
        args.append(int(ref))
    if after is not None:
        sql += " AND event_id>?"
        args.append(int(after))
    r = conn.execute(sql + " ORDER BY event_id LIMIT 1", args).fetchone()
    return None if r is None else (int(r[0]), int(r[1] or 0), r[2])


def _set(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int, key: str, label: str,
         loss_event: int, once_per_key: bool) -> Insanity:
    """The condition (not a second one with this key while one is active, when once_per_key) and its event."""
    conn = svc.conn
    active = conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND bot_key=? "
                          "AND removed_at IS NULL", (int(campaign_id), int(investigator_id), key)).fetchone()
    if active is None or not once_per_key:
        conn.execute("INSERT INTO campaign_conditions (campaign_id, investigator_id, label, added_by, bot_key) "
                     "VALUES (?, ?, ?, ?, ?)", (int(campaign_id), int(investigator_id), label, str(actor_id), key))
    ev = svc._log(campaign_id, actor_id, INSANITY, investigator_id, key, None, label, ref_id=int(loss_event))
    return Insanity(key, label, ev)


def assess(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int,
           event_id: Optional[int], lang: str) -> Optional[News]:
    """After a writer logged a SAN change (event_id: its resource event): None unless it is a loss. Sets what the loss
    brings, once: indefinite insanity when it takes the day's total to a fifth of the day's starting Sanity (once a
    day), permanent insanity at 0 (once per loss). Asked again for the same loss, it finds what it set then.
    actor_id: who made the change (the conditions and events are under their name)."""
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
        old, new = (_int(r[2]), _int(r[3])) if r is not None and r[0] == "resource" and r[1] == "san" else (None, None)
        p = svc._participant(campaign_id, investigator_id)
        inv = repo.get(conn, int(investigator_id))
        if old is None or new is None or new >= old or p is None or inv is None:
            conn.rollback()
            return None
        ruleset = svc.channel_rules(campaign_id)[1].ruleset
        st = day_state(conn, campaign_id, investigator_id)
        ll = _label_lang(lang)
        found: List[Insanity] = []
        # indefinite: once a day
        done = _insanity_event(conn, campaign_id, investigator_id, INDEFINITE, after=st.start_event)
        if done is not None and done[1] == int(event_id):
            found.append(Insanity(INDEFINITE, done[2], done[0]))
        elif done is None and st.threshold is not None and st.lost >= st.threshold:
            found.append(_set(svc, actor_id, campaign_id, investigator_id, INDEFINITE,
                              render("s2_cond_indefinite", ll), event_id, True))
        # permanent: Sanity reached 0 with this loss
        if new == 0:
            done = _insanity_event(conn, campaign_id, investigator_id, PERMANENT, ref=event_id)
            found.append(Insanity(PERMANENT, done[2], done[0]) if done is not None else
                         _set(svc, actor_id, campaign_id, investigator_id, PERMANENT,
                              render("s2_cond_permanent", ll), event_id, True))
        # the temporary insanity of this loss, once its INT roll succeeded (found again on a replay)
        done = _insanity_event(conn, campaign_id, investigator_id, TEMPORARY, ref=event_id)
        if done is not None:
            found.append(Insanity(TEMPORARY, done[2], done[0]))
        rolled = int_rolled(conn, campaign_id, investigator_id, event_id)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return News(int(campaign_id), int(investigator_id), inv.name, str(p.user_id), ruleset, int(event_id), old - new,
                new, st, tuple(found), rolled)


def int_rolled(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, event_id: int) -> bool:
    return conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND kind=? "
                        "AND ref_id=?", (int(campaign_id), int(investigator_id), INT_ROLL,
                                         int(event_id))).fetchone() is not None


def check_int(conn: sqlite3.Connection, user_id: object, news: News) -> None:
    """Refusals of "Roll INT" before anything is rolled: the loss's player only, once per loss, while they play."""
    if str(user_id) != news.user_id:
        raise InvalidState(Msg("s2_int_not_yours", name=news.name))
    if int_rolled(conn, news.campaign_id, news.investigator_id, news.event_id):
        raise InvalidState(Msg("s2_int_done", name=news.name))
    p = CampaignService(conn)._participant(news.campaign_id, news.investigator_id)
    if p is None or p.status != "active":
        raise InvalidState(Msg("rs3_left", name=news.name))


@dataclass(frozen=True)
class IntResult:
    success: bool
    roll_id: int
    hours: Optional[int]
    insanity: Optional[Insanity]


def int_result(conn: sqlite3.Connection, user_id: object, news: News, roll_id: int, success: bool,
               lang: str) -> IntResult:
    """The INT roll's result read for the player, once per loss: a failure, no insanity; a success, temporarily
    insane for 1D10 hours (rolled here) and the condition set."""
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        check_int(conn, user_id, news)
        svc._log(news.campaign_id, user_id, INT_ROLL, news.investigator_id, "int", None,
                 f"#{int(roll_id)} {'success' if success else 'failure'}", ref_id=news.event_id)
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


def mythos(conn: sqlite3.Connection, actor_id: object, campaign_id: int, insanity_event: int) -> MythosResult:
    """"The Mythos caused it", pressed by a Keeper or assistant: once per insanity."""
    svc = CampaignService(conn)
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
        inv = svc.entry(actor_id, campaign_id, iid).investigator      # still an active participant
        if conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                        (MYTHOS, int(insanity_event))).fetchone() is not None:
            raise InvalidState(Msg("s2_mythos_done", name=inv.name))
        before = conn.execute("SELECT COUNT(*) FROM campaign_events WHERE kind=? AND investigator_id=?",
                              (MYTHOS, iid)).fetchone()[0]
        gain = MYTHOS_FIRST if not before else MYTHOS_LATER
        cm_old = int(inv.skills.get(CTHULHU_MYTHOS, 0) or 0)
        cm_new = min(99, cm_old + gain)
        max_old, san_old = inv.derived().san_max, inv.san
        touch(conn, iid)
        repo.set_skill(conn, iid, CTHULHU_MYTHOS, cm_new)
        svc._log(campaign_id, actor_id, MYTHOS, iid, CTHULHU_MYTHOS, cm_old, cm_new, ref_id=int(insanity_event))
        fresh = repo.get(conn, iid)
        max_new = fresh.derived().san_max
        if fresh.san_current is not None and max_new is not None and int(fresh.san_current) > max_new:
            svc._set_value(campaign_id, iid, "san", max_new)
            svc._log(campaign_id, actor_id, MYTHOS_SAN, iid, "san", fresh.san_current, max_new,
                     ref_id=int(insanity_event))
            fresh = repo.get(conn, iid)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return MythosResult(inv.name, gain, not before, cm_old, cm_new, int(max_old), int(max_new), san_old, fresh.san)


def latest_san_event(conn: sqlite3.Connection, campaign_id: int, investigator_id: int) -> Optional[int]:
    """The latest SAN resource event of a participant (for a writer that does not hand back its event's id)."""
    r = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
                     "AND kind='resource' AND field='san'", (int(campaign_id), int(investigator_id))).fetchone()
    return None if r is None or r[0] is None else int(r[0])


def pulp_san_event(conn: sqlite3.Connection, pulp_event_id: Optional[int]) -> Optional[int]:
    """The SAN resource event a Pulp action wrote (its ref_id is the action's pulp_events row)."""
    if pulp_event_id is None:
        return None
    r = conn.execute("SELECT event_id FROM campaign_events WHERE kind='resource' AND field='san' AND ref_id=?",
                     (int(pulp_event_id),)).fetchone()
    return None if r is None else int(r[0])


__all__ = ["DayRow", "DayState", "INDEFINITE", "INT_LOSS", "IntResult", "Insanity", "MythosResult", "News",
           "PERMANENT", "TEMPORARY", "assess", "begin_day", "check_int", "current_day", "day_line", "day_state",
           "int_result", "int_rolled", "latest_san_event", "mythos", "pulp_san_event"]
