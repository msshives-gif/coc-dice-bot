"""Pushing a failed roll (docs/ROLLS.md, "Pushed rolls"): a second and final attempt at the same check.

A push is its own ``rolls`` row (``attempt='pushed'``, ``parent_roll_id`` the first roll), rolled with the first
roll's subject, target, required difficulty and bonus or penalty dice (the dice as the first roll stood, after any
talent). Whether a roll can be pushed is decided by ``refusal``, the one decision for the button and for the press;
"once" is decided again inside the transaction that writes the pushed roll, from the stored rows.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from cocbot.characters.service import InvalidState
from cocbot.i18n import Msg
from cocbot.mechanics.checks import SuccessLevel
from cocbot.mechanics.dice import roll_d100_bonus_penalty_candidates
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import Roll, RollService, _parse_ts

PUSH_LINE_MAX = 200             # the player's line: what the investigator does to push it
NO_PUSH_SUBJECTS = ("LUCK", "SAN")


@dataclass(frozen=True)
class PushOutcome:
    roll: Roll                  # the pushed roll
    first: Roll                 # the roll it pushes, read after the push


def _luck_paid(conn, roll: Roll) -> bool:
    """Luck spent on the roll after it, or paid for a talent part declared with it (or a roll it replaces)."""
    if roll.luck_spent:
        return True
    from cocbot.pulp.roll_talents import chain_rows
    return any(t.luck_cost for t in chain_rows(conn, roll.id))


def _combat(conn, roll: Roll) -> bool:
    """A Fighting or Firearms skill (any specialization: their categories) or Dodge: never pushed."""
    if roll.subject_kind != "skill" or not roll.subject_key:
        return False
    if roll.subject_key == "dodge":
        return True
    r = conn.execute("SELECT category_key FROM skill_defs WHERE key=?", (roll.subject_key,)).fetchone()
    return r is not None and r[0] in ("combat", "shooting")


def refusal(svc: RollService, roll: Roll) -> Optional[Msg]:
    """Why ``roll`` cannot be pushed now (None: it can). Skill and characteristic checks only, not Luck or Sanity;
    not a combat skill (Fighting, Firearms, Dodge), a success, a fumble, a pushed roll, a roll that took Luck, a roll
    replaced by another, or any roll but the roller's latest with that investigator; once; within the 30 minutes the
    roll's other buttons work."""
    if roll.subject_kind not in ("skill", "characteristic") or roll.investigator_id is None or (
            roll.subject_kind == "characteristic" and roll.subject_key in NO_PUSH_SUBJECTS):
        return Msg("push_not_kind")
    if roll.opposed_of is not None:             # lane Po: an opposed roll cannot be pushed
        return Msg("po_no_push")
    if _combat(svc.conn, roll):
        return Msg("push_not_combat")
    if roll.attempt != "original":
        return Msg("push_not_pushed")
    if roll.pushed_by is not None:
        return Msg("push_already", id=roll.pushed_by)
    if roll.replaced_by is not None:
        return Msg("push_replaced", id=roll.replaced_by)
    if not svc._is_latest(roll):                # the rule Luck and the after-roll talents follow
        return Msg("push_not_latest")
    if roll.met:
        return Msg("push_not_failed")
    if roll.natural_level == SuccessLevel.FUMBLE:
        return Msg("push_not_fumble")
    if _luck_paid(svc.conn, roll):
        return Msg("push_not_luck")
    if (svc.clock() - _parse_ts(roll.created_at)).total_seconds() > LUCK_WINDOW_SECONDS:
        return Msg("push_expired")
    return None


def can_push(svc: RollService, roll: Roll) -> bool:
    return refusal(svc, roll) is None


def push(svc: RollService, user_id: object, roll_id: int, line: str) -> PushOutcome:
    """Push the caller's roll: the pushed roll is written in one transaction, after the refusal is decided again
    from what is stored (a second press, or a press racing it, is told the roll was already pushed). Raises NotFound
    for anyone but the roller."""
    if not str(line or "").strip():
        raise InvalidState(Msg("push_line_needed"))
    conn = svc.conn
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        first = svc.get(user_id, roll_id)
        why = refusal(svc, first)
        if why is not None:
            raise InvalidState(why)
        dice = roll_d100_bonus_penalty_candidates(bp=first.bonus_penalty)
        new_id = svc.insert_replacement(first, dice, first.bonus_penalty, first.difficulty, pushed_from=first.id)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return PushOutcome(svc._get(new_id), svc._get(first.id))  # type: ignore[arg-type]


__all__ = ["NO_PUSH_SUBJECTS", "PUSH_LINE_MAX", "PushOutcome", "can_push", "push", "refusal"]
