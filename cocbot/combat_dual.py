"""Batch 16, lane D: dual wielding, a /check option (Pulp Cthulhu p. 71, an optional rule; docs/ROLLS.md "Dual
wielding").

A /check made with dual:True is one hand's attack of a pair: the second hand is its own /check (its own skill and
weapon), so each attack's roll, ammunition and damage follow their usual rules. The option adds one penalty die to the
roll (to each shot of several shots, one die and no more: the multiple-shots die is not added on top) and widens the
fumble band by the number the roll has to reach (cocbot.combat.dual_fumble_min). The weapon picked for the roll is
marked dual in its stored snapshot (cocbot.combat_pick), so every later judging of the roll keeps the band.

Refused in words where the page does not give it: outside a Pulp game (the Keeper Rulebook has no rule for a weapon
in each hand), on a roll that is neither a Fighting nor a Firearms attack (Dodge, Throw, bows, a plain skill), with no
weapon, and with automatic fire (the page speaks of single and several shots; ours) or a combined roll.
"""
from __future__ import annotations

import dataclasses
from typing import Optional

from cocbot import combat as C
from cocbot.characters.service import InvalidState
from cocbot.i18n import Msg
from cocbot.rulesets import PULP

NOT_ATTACKS = ("dodge",)                # a combat-category skill that is no attack


def _attack_family(conn, skill_key: Optional[str]) -> Optional[str]:
    fam = C.family(conn, skill_key)
    return fam if fam in (C.MELEE, C.FIREARM) and skill_key not in NOT_ATTACKS else None


def before_pick(conn, plan) -> None:
    """Before the weapon question: a Pulp game, and an attack skill (a number roll is checked by its weapon)."""
    if getattr(plan.rules, "ruleset", None) != PULP:
        raise InvalidState(Msg("b16d_dual_not_7e"))
    t = plan.target
    if t.kind == "skill" and _attack_family(conn, t.key) is None:
        raise InvalidState(Msg("b16d_dual_not_attack", skill=t.label))
    if t.kind not in ("skill", "numeric"):
        raise InvalidState(Msg("b16d_dual_not_attack", skill=t.label))


def after_pick(conn, plan, pick):
    """The weapon for this hand: a weapon (fists count, Pulp Cthulhu p. 71), of a Fighting or Firearms skill; marked."""
    if pick is None or pick.source == "none":
        raise InvalidState(Msg("b16d_dual_no_weapon"))
    if _attack_family(conn, pick.skill or plan.target.key) is None:
        raise InvalidState(Msg("b16d_dual_not_attack", skill=pick.name or plan.target.label))
    return dataclasses.replace(pick, dual=True)


def with_args(args, *, bullets: bool = False) -> Optional[str]:
    """The i18n key of the refusal of dual:True with the command's other options (None: allowed): automatic fire, a
    combined roll, and a penalty die that cannot be added (already the most)."""
    from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE
    if bullets:
        return "b16d_dual_no_auto"
    if getattr(args, "also", None):
        return "b16d_dual_no_combined"
    if int(args.bonus_penalty) <= -MAX_BONUS_PENALTY_DICE:
        return "b16d_dual_most_dice"
    return None


def is_dual(conn, roll_id: Optional[int]) -> bool:
    from cocbot.combat_pick import of_roll
    pick = of_roll(conn, roll_id)
    return bool(pick is not None and pick.dual)


def line(conn, roll, lang: str) -> Optional[str]:
    """The roll's post: which die and which fumble band came from the option; None for a roll made without it."""
    from cocbot.i18n import render
    from cocbot.rolls.rules import threshold
    if roll is None or not is_dual(conn, roll.id):
        return None
    need = threshold(int(roll.target), roll.difficulty)
    # fix FX16T, ZT-5a: with a bonus die the option's penalty die cancels and none is rolled for it; the band stays
    key = "fx16t_dual_cancelled" if int(roll.bonus_penalty) >= 0 else "b16d_dual_line"
    return render(key, lang, need=need, low=C.dual_fumble_min(need))
