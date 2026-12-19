"""Opposed rolls (docs/ROLLS.md, "Opposed rolls"): two sides roll, each with its own skill, characteristic or value.

The side that starts is a /check with ``opposed:True``: a ``rolls`` row whose ``opposed_of`` is its own id (migration
110). The answer is another ``rolls`` row, rolled by someone else, whose ``opposed_of`` is the starter's id. Neither
side takes Luck, after-roll talents or a push; each side gets /check's automatic talent die. "Once" is decided inside the ``BEGIN IMMEDIATE`` transaction that writes the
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
    by: str                     # "level", "value" or "impasse"; sweep C, a combat roll: "hit", "dodged", "fought",
                                # "no_hit" (two failures) or "ask" (the Keeper says whether the defender dodged)
    already: bool = False       # the answer was stored before this press
    combat: Optional[str] = None        # sweep C: "dodge", "fight_back" or "ask" for an attack (cocbot.combat)
    attacker_id: Optional[int] = None   # sweep C: the attacking side's roll
    assumed: Optional[str] = None       # fx12b: "started" (the attacker taken as the side that started) or "swapped"


def compare(first: Roll, second: Roll) -> Tuple[Optional[Roll], str]:
    """The better level wins; the same level, the higher value; the same value too, an impasse."""
    a, b = _RANK[first.effective_level], _RANK[second.effective_level]
    if a != b:
        return (first if a > b else second), "level"
    if first.target != second.target:
        return (first if first.target > second.target else second), "value"
    return None, "impasse"


def judge_attack(case: str, attacker: Roll, defender: Roll) -> Tuple[Optional[Roll], str]:
    """Sweep C (Keeper Rulebook p. 103, manoeuvres p. 106): an attack against a Dodge or against fighting back. Two
    failures: no one is hit. Against a Dodge the attacker hits only with the better level; a tie dodges. Against
    fighting back the attacker hits with the same level or better; the defender's better level hits the attacker."""
    a, d = _RANK[attacker.effective_level], _RANK[defender.effective_level]
    if a == 0 and d == 0:
        return None, "no_hit"
    if case == "dodge":
        return (attacker, "hit") if a > d else (defender, "dodged")
    return (attacker, "hit") if a >= d else (defender, "fought")


def _result(svc: RollService, first_id: int, second_id: int, already: bool = False) -> Opposed:
    first, second = svc._get(first_id), svc._get(second_id)
    from cocbot.combat import attack_case
    case, attacker = attack_case(svc.conn, first, second)  # type: ignore[arg-type]
    if case is None:
        winner, by = compare(first, second)  # type: ignore[arg-type]
        return Opposed(first, second, winner, by, already)  # type: ignore[arg-type]
    if case == "firearm":           # fx12b: no winner, no damage from here: the shooter's own /check decides (K p. 113)
        return Opposed(first, second, None, "firearm", already, "firearm", attacker.id)  # type: ignore[arg-type,union-attr]
    from cocbot.combat import assumed_attacker
    assumed = assumed_attacker(svc.conn, first, second)   # fx12b
    if case == "ask":
        return Opposed(first, second, None, "ask", already, "ask", attacker.id, assumed)  # type: ignore[arg-type,union-attr]
    defender = second if attacker.id == first.id else first  # type: ignore[union-attr]
    winner, by = judge_attack(case, attacker, defender)  # type: ignore[arg-type]
    return Opposed(first, second, winner, by, already, case, attacker.id, assumed)  # type: ignore[arg-type,union-attr]


def _begin(conn) -> None:
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def _refuse_kind(plan: CheckPlan) -> None:
    """Not a Sanity or Luck check: neither is opposed (and a Sanity check keeps the Keeper's loss button)."""
    if plan.target.kind == "characteristic" and plan.target.key in ("SAN", "LUCK"):
        raise InvalidState(Msg("po_not_kind"))


def _roll(svc: RollService, plan: CheckPlan, user_id, guild_id, channel_id, bonus_penalty: int,
          talents: bool = True) -> Roll:
    """One side, rolled as /check rolls it for that investigator: the automatic talent die included unless the
    starter's /check said talents:False (sweep C)."""
    from cocbot.pulp.roll_talents import RollTalentService
    return RollTalentService(svc.conn, clock=svc.clock).roll_auto(plan, user_id, guild_id=guild_id,
                                                                  channel_id=channel_id, bonus_penalty=bonus_penalty,
                                                                  talents_on=talents)


def start(svc: RollService, plan: CheckPlan, user_id: object, *, guild_id: Optional[object] = None,
          channel_id: Optional[object] = None, bonus_penalty: int = 0, talents: bool = True) -> Roll:
    """Roll and store the first side (regular difficulty, never private), marked as starting an opposed roll."""
    if plan.private:
        raise InvalidState(Msg("po_options"))
    _refuse_kind(plan)
    conn = svc.conn
    _begin(conn)
    try:
        roll = _roll(svc, plan, user_id, guild_id, channel_id, bonus_penalty, talents)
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
        _refuse_kind(plan)
        if plan.target.kind != "numeric" and plan.target.investigator is None:
            raise InvalidState(Msg("po_needs_investigator"))      # a name is the presser's own investigator's value
        if plan.target.kind == "numeric" and plan.campaign is not None and \
                svc.campaigns.role_of(plan.campaign.id, user_id) not in KEEPER_ROLES:
            raise InvalidState(Msg("po_number_keeper"))
        second = _roll(svc, plan, user_id, guild_id, channel_id, bonus_penalty)
        conn.execute("UPDATE rolls SET opposed_of=? WHERE roll_id=?", (first.id, second.id))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return _result(svc, first.id, second.id)


def choose_defence(svc: RollService, first_id: int, defence: str, user_id: object) -> Opposed:
    """Sweep C: the Keeper's answer to an attack whose defender the bot cannot read (a typed value against a Fighting
    skill): "dodge" or "fight_back", stored once (a second answer keeps the first); the judged result."""
    from cocbot.combat import set_defence
    if defence not in ("dodge", "fight_back"):
        raise InvalidState(Msg("sw_c_ask_bad"))
    out = answered(svc, first_id)
    if out is None:
        raise NotFound(Msg("po_not_found"))
    set_defence(svc.conn, first_id, defence, user_id)
    return answered(svc, first_id)  # type: ignore[return-value]


def swap_attacker(svc: RollService, first_id: int, user_id: object) -> Tuple[Opposed, bool]:
    """fx12b: a Keeper's "the other side attacked" for an attack whose attacker was taken as the side that started
    (Opposed.assumed "started"): stored once, refused once damage was rolled from it; the re-judged result, and
    whether it was stored now. A tick the old judgement had let a side set and the new one does not is taken back."""
    from cocbot import combat as C
    from cocbot.rolls.improvement import withdraw_unearned
    conn = svc.conn
    out = answered(svc, first_id)
    if out is None:
        raise NotFound(Msg("po_not_found"))
    if out.assumed == "swapped":
        return out, False
    if out.assumed != "started":
        raise InvalidState(Msg("fx12b_swap_not_here"))
    if C.damage_rolled(conn, out.first.id) or C.damage_rolled(conn, out.second.id):
        raise InvalidState(Msg("fx12b_swap_damage_done"))
    _begin(conn)
    try:
        new = C.swap_attacker(conn, first_id, user_id)
        for rid in (out.first.id, out.second.id):
            withdraw_unearned(conn, rid)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return answered(svc, first_id), new  # type: ignore[return-value]


__all__ = ["OPPOSED_WINDOW_SECONDS", "Opposed", "answer", "answered", "choose_defence", "compare", "judge_attack", "swap_attacker",
           "start"]
