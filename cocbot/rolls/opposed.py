"""Opposed rolls (docs/ROLLS.md, "Opposed rolls"): two sides roll, each with its own skill, characteristic or value.

The side that starts is a /check with ``opposed:True``: a ``rolls`` row whose ``opposed_of`` is its own id (migration
110). The answer is another ``rolls`` row, rolled by someone else, whose ``opposed_of`` is the starter's id. Neither
side takes Luck, talents or a push. "Once" is decided inside the ``BEGIN IMMEDIATE`` transaction that writes the
answer, from the stored rows (and the unique index on the answer refuses a second one).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from cocbot.campaigns.checks import CheckPlan
from cocbot.campaigns.service import KEEPER_ROLES
from cocbot.characters.service import InvalidState, NotFound
from cocbot.i18n import Msg
from cocbot.mechanics.checks import SuccessLevel
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import Roll, RollService, _parse_ts

OPPOSED_WINDOW_SECONDS = LUCK_WINDOW_SECONDS        # the window of a roll's other buttons
# critical over extreme over hard over regular over a failure or a fumble (Keeper Rulebook pp. 90-91)
_RANK = {SuccessLevel.FUMBLE: 0, SuccessLevel.FAIL: 0, SuccessLevel.SUCCESS: 1, SuccessLevel.HARD: 2,
         SuccessLevel.EXTREME: 3, SuccessLevel.CRITICAL: 4}


@dataclass(frozen=True)
class Opposed:
    first: Roll                 # the side that started it
    second: Roll                # the side that answered
    winner: Optional[Roll]      # None: an impasse
    by: str                     # "level", "value" or "impasse"
    already: bool = False       # the answer was stored before this press


def compare(first: Roll, second: Roll) -> Tuple[Optional[Roll], str]:
    """The better level wins; the same level, the higher value; the same value too, an impasse."""
    a, b = _RANK[first.effective_level], _RANK[second.effective_level]
    if a != b:
        return (first if a > b else second), "level"
    if first.target != second.target:
        return (first if first.target > second.target else second), "value"
    return None, "impasse"


def _result(svc: RollService, first_id: int, second_id: int, already: bool = False) -> Opposed:
    first, second = svc._get(first_id), svc._get(second_id)
    winner, by = compare(first, second)  # type: ignore[arg-type]
    return Opposed(first, second, winner, by, already)  # type: ignore[arg-type]


def _begin(conn) -> None:
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def start(svc: RollService, plan: CheckPlan, user_id: object, *, guild_id: Optional[object] = None,
          channel_id: Optional[object] = None, bonus_penalty: int = 0) -> Roll:
    """Roll and store the first side (regular difficulty, never private), marked as starting an opposed roll."""
    if plan.private:
        raise InvalidState(Msg("po_options"))
    conn = svc.conn
    _begin(conn)
    try:
        roll = svc.roll_check(plan, user_id, guild_id=guild_id, channel_id=channel_id, bonus_penalty=bonus_penalty,
                              commit=False)
        conn.execute("UPDATE rolls SET opposed_of=roll_id WHERE roll_id=?", (roll.id,))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return svc._get(roll.id)  # type: ignore[return-value]


def answered(svc: RollService, first_id: int) -> Optional[Opposed]:
    """The stored result of the opposed roll started by ``first_id``, or None while it is unanswered."""
    r = svc.conn.execute("SELECT roll_id FROM rolls WHERE opposed_of=? AND roll_id<>?",
                         (int(first_id), int(first_id))).fetchone()
    return None if r is None else _result(svc, int(first_id), int(r[0]), already=True)


def answer(svc: RollService, first_id: int, user_id: object, plan_for: Callable[[object], CheckPlan], *,
           guild_id: Optional[object] = None, channel_id: Optional[object] = None,
           bonus_penalty: int = 0) -> Opposed:
    """Roll the other side for ``user_id`` with the plan ``plan_for(conn)`` makes (the presser's own investigator, or
    a typed number). Decided in one transaction from what is stored: an opposed roll already answered returns that
    result (``already``); the starter cannot answer; after the window nobody can. A number in a campaign's channel
    is a non-player character's value: only a Keeper or assistant there may type one."""
    conn = svc.conn
    _begin(conn)
    try:
        first = svc._get(first_id)
        if first is None or first.opposed_of != first.id:
            raise NotFound(Msg("po_not_found"))
        done = answered(svc, first.id)
        if done is not None:
            conn.rollback()
            return done
        if str(user_id) == first.user_id:
            raise InvalidState(Msg("po_own"))
        if (svc.clock() - _parse_ts(first.created_at)).total_seconds() > OPPOSED_WINDOW_SECONDS:
            raise InvalidState(Msg("po_expired"))
        plan = plan_for(conn)
        if plan.target.kind == "numeric" and plan.campaign is not None and \
                svc.campaigns.role_of(plan.campaign.id, user_id) not in KEEPER_ROLES:
            raise InvalidState(Msg("po_number_keeper"))
        second = svc.roll_check(plan, user_id, guild_id=guild_id, channel_id=channel_id,
                                bonus_penalty=bonus_penalty, commit=False)
        conn.execute("UPDATE rolls SET opposed_of=? WHERE roll_id=?", (first.id, second.id))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return _result(svc, first.id, second.id)


__all__ = ["OPPOSED_WINDOW_SECONDS", "Opposed", "answer", "answered", "compare", "start"]
