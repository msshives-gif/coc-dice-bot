"""Lane B3: improvement ticks and the development phase (docs/ROLLS.md "Improvement").

* A roll that earns an improvement check (``Roll.improvement_eligible``, which follows the campaign's tick rule) offers
  its roller a "Tick" button for the Luck window; pressing it sets ``investigator_skills.improvement_mark``. On an
  opposed roll only the winning side offers it (the losing side under the failure house rule). A skill not trained yet
  gets a row at its base value to hold the mark.
* The development phase rolls 1D100 for each ticked skill: over the value, or over 95, adds 1D10; then every tick
  is cleared. A skill that reaches 90 this way gives 2D6 Sanity, up to the maximum (KRB p. 94). In a campaign the
  gains and the Sanity go to its history (the Sanity as a ``resource`` change, as the campaign's writers log it).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Optional, Tuple

from cocbot.characters.models import STATUS_READY, Investigator
from cocbot.characters.service import InvalidState, NotFound, ValidationError, playing_campaign, touch
from cocbot.db import repo_investigators as repo
from cocbot.i18n import Msg
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS, NO_IMPROVEMENT_SKILLS
from cocbot.rolls.service import Roll, RollService, _parse_ts, _utcnow

TICK_WINDOW_SECONDS = LUCK_WINDOW_SECONDS       # the tick is offered with the roll's other buttons
SANITY_SKILL_LEVEL = 90


# --- ticks -------------------------------------------------------------------------------------------------------
def ticked(conn: sqlite3.Connection, investigator_id: int) -> Dict[str, int]:
    """The investigator's ticked skills and their values."""
    return {str(r[0]): int(r[1]) for r in conn.execute(
        "SELECT skill_key, value FROM investigator_skills WHERE investigator_id=? AND specialization='' "
        "AND improvement_mark=1 ORDER BY skill_key", (int(investigator_id),))}


def is_ticked(conn: sqlite3.Connection, investigator_id: int, skill_key: str) -> bool:
    return conn.execute("SELECT 1 FROM investigator_skills WHERE investigator_id=? AND skill_key=? "
                        "AND specialization='' AND improvement_mark=1",
                        (int(investigator_id), skill_key)).fetchone() is not None


def _side_ok(conn: sqlite3.Connection, roll: Roll) -> bool:
    """An opposed roll: only the winner's side (the loser's under the failure rule); none before the answer or on an
    impasse."""
    if roll.opposed_of is None:
        return True
    from cocbot.rolls.opposed import answered
    out = answered(RollService(conn), roll.opposed_of)
    if out is None or out.winner is None:
        return False
    won = out.winner.id == roll.id
    return won if roll.rules.improvement_on != "failure" else not won


def qualifies(conn: sqlite3.Connection, roll: Roll) -> bool:
    """The roll earns a tick for its roller's own finished investigator."""
    if not roll.improvement_eligible or roll.investigator_id is None or not roll.subject_key:
        return False
    r = conn.execute("SELECT owner_user_id, status FROM investigators WHERE investigator_id=?",
                     (int(roll.investigator_id),)).fetchone()
    if r is None or str(r[0]) != str(roll.user_id) or r[1] != STATUS_READY:
        return False
    if conn.execute("SELECT 1 FROM skill_defs WHERE key=?", (roll.subject_key,)).fetchone() is None:
        return False
    return _side_ok(conn, roll)


def _age(roll: Roll, now: Optional[datetime]) -> float:
    return ((now or _utcnow()) - _parse_ts(roll.created_at)).total_seconds()


def offer(conn: sqlite3.Connection, roll: Roll, now: Optional[datetime] = None) -> bool:
    """Whether the roll's message carries the Tick button now."""
    return (qualifies(conn, roll) and _age(roll, now) <= TICK_WINDOW_SECONDS
            and not is_ticked(conn, roll.investigator_id, roll.subject_key))      # type: ignore[arg-type]


def shows_ticked(conn: sqlite3.Connection, roll: Roll) -> bool:
    """Whether the roll's message says its skill is ticked (by this roll or before it)."""
    return qualifies(conn, roll) and is_ticked(conn, roll.investigator_id, roll.subject_key)  # type: ignore[arg-type]


def _mark(conn: sqlite3.Connection, inv: Investigator, key: str, on: bool) -> bool:
    """Set or clear the mark; a skill with no row gets one at its base value. Whether anything changed."""
    cur = conn.execute("UPDATE investigator_skills SET improvement_mark=? WHERE investigator_id=? AND skill_key=? "
                       "AND specialization='' AND improvement_mark<>?", (int(on), inv.id, key, int(on)))
    if cur.rowcount or not on or key in inv.skills:
        return bool(cur.rowcount)
    from cocbot.occupations.service import skill_bases
    base = skill_bases(conn, inv).get(key) or 0
    conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, improvement_mark) "
                 "VALUES (?, ?, '', ?, 1)", (inv.id, key, int(base)))
    return True


def _begin(conn: sqlite3.Connection) -> None:
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def tick_from_roll(conn: sqlite3.Connection, user_id: object, roll_id: int,
                   now: Optional[datetime] = None) -> Tuple[Roll, bool]:
    """The roller's Tick press: (the roll, whether it set the tick now; False: it was already ticked). Others get
    NotFound (RollService.get)."""
    _begin(conn)
    try:
        roll = RollService(conn).get(user_id, roll_id)
        if not qualifies(conn, roll):
            raise InvalidState(Msg("b3_tick_not_earned"))
        if _age(roll, now) > TICK_WINDOW_SECONDS:
            raise InvalidState(Msg("b3_tick_expired"))
        inv = repo.get(conn, int(roll.investigator_id))            # type: ignore[arg-type]
        new = _mark(conn, inv, roll.subject_key, True)               # type: ignore[arg-type]
        if new:
            touch(conn, inv.id)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return roll, new


def set_tick(conn: sqlite3.Connection, actor_id: object, investigator_id: int, skill: str, on: bool
             ) -> Tuple[Investigator, str, bool]:
    """The player's own tick set or cleared by hand: (investigator, skill key, whether it changed)."""
    from cocbot.characters.service import InvestigatorService
    from cocbot.db.repo_skill_defs import resolve_skill
    svc = InvestigatorService(conn)
    with svc.writing(actor_id, investigator_id) as inv:
        sd = resolve_skill(skill, conn=conn)
        if sd is None:
            raise ValidationError(Msg("b3_tick_unknown", skill=str(skill)))
        if sd.key in NO_IMPROVEMENT_SKILLS:
            raise ValidationError(Msg("b3_tick_never", skill=sd.key))
        if inv.status != STATUS_READY:
            raise InvalidState(Msg("b3_not_finished", name=inv.name))
        changed = _mark(conn, inv, sd.key, on)
        conn.commit()
    return svc.get(actor_id, inv.id), sd.key, changed


# --- the development phase ---------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Gain:
    skill: str
    roll: int           # the 1D100
    old: int
    new: int            # old when it did not improve
    die: int = 0        # the 1D10 added
    sanity: int = 0     # 2D6 Sanity for reaching 90


@dataclass(frozen=True)
class Development:
    investigator: Investigator          # as read before the phase
    gains: Tuple[Gain, ...]             # empty: nothing was ticked
    san_before: Optional[int] = None
    san_after: Optional[int] = None
    campaign_id: Optional[int] = None


def develop(conn: sqlite3.Connection, actor_id: object, investigator_id: int, rng, *,
            campaign_id: Optional[int] = None) -> Development:
    """Roll every ticked skill of one investigator, write the gains, clear its ticks and give the Sanity; one
    transaction. Outside a campaign only the owner, and not while it plays in one (its campaign's phase does it); in a
    campaign its player or one of the campaign's Keepers, while it is an active participant there."""
    from cocbot.campaigns.sheet_log import DEVELOP, log_sheet_change
    _begin(conn)
    try:
        inv = repo.get(conn, int(investigator_id))
        if inv is None or inv.is_archived:
            raise NotFound(Msg("b3_dev_not_found"))
        svc = None
        if campaign_id is None:
            if inv.owner_user_id != str(actor_id):
                raise NotFound(Msg("b3_dev_not_found"))
            where = playing_campaign(conn, inv.id)
            if where is not None:
                raise InvalidState(Msg("b3_dev_in_campaign", name=inv.name, campaign=where))
        else:
            from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
            svc = CampaignService(conn)
            camp = svc._campaign(campaign_id)
            p = svc._participant(campaign_id, inv.id)
            if camp is None or camp.status != "active" or p is None or p.status != "active":
                raise InvalidState(Msg("not_in_campaign"))
            if inv.owner_user_id != str(actor_id) and svc.role_of(campaign_id, actor_id) not in KEEPER_ROLES:
                raise InvalidState(Msg("b3_dev_not_yours", name=inv.name))
        if inv.status != STATUS_READY:
            raise InvalidState(Msg("b3_not_finished", name=inv.name))
        marks = ticked(conn, inv.id)
        if not marks:
            conn.commit()
            return Development(inv, (), campaign_id=campaign_id)
        touch(conn, inv.id)
        gains = []
        for key, value in marks.items():
            d = int(rng.randint(1, 100))
            die = int(rng.randint(1, 10)) if d > value or d > 95 else 0
            new = value + die
            san = 0
            if die and value < SANITY_SKILL_LEVEL <= new:
                san = int(rng.randint(1, 6)) + int(rng.randint(1, 6))
            if die:
                conn.execute("UPDATE investigator_skills SET value=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                             "WHERE investigator_id=? AND skill_key=? AND specialization=''", (new, inv.id, key))
                log_sheet_change(conn, inv.id, inv.status, actor_id, DEVELOP, key, value, new,
                                 campaign_id=campaign_id)
            gains.append(Gain(key, d, value, new, die, san))
        conn.execute("UPDATE investigator_skills SET improvement_mark=0 WHERE investigator_id=?", (inv.id,))
        total = sum(g.sanity for g in gains)
        before = after = inv.san
        if total and before is not None:
            maximum = inv.derived().san_max
            after = min(maximum, before + total) if maximum is not None else before + total
            if after != before:
                if svc is not None:
                    svc._set_value(campaign_id, inv.id, "san", after)              # type: ignore[arg-type]
                    svc._log(campaign_id, actor_id, "resource", inv.id, "san", before, after)  # type: ignore[arg-type]
                else:
                    repo.update(conn, inv.id, {"san_current": after})
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return Development(inv, tuple(gains), before, after, campaign_id)


__all__ = ["Development", "Gain", "TICK_WINDOW_SECONDS", "develop", "is_ticked", "offer", "qualifies", "set_tick",
           "shows_ticked", "tick_from_roll", "ticked"]
