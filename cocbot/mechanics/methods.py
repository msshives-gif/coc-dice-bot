"""Sweep P: the other ways to set characteristics at creation, beside rolling and typing (docs/ROLLS.md
"Characteristics: point buy and quick fire").

* Point buy, standard 7e (Keeper Rulebook p. 48; Investigator Handbook p. 60): 460 points over the eight
  characteristics, each from 15 to 90; INT and SIZ under 40 only with the Keeper's agreement (a note here, not a
  refusal). The Pulp book gives no point buy, so a Pulp hero is not offered one (ours: the plainer reading).
* Quick fire: standard 7e assigns 40, 50, 50, 50, 60, 60, 70, 80 (Keeper Rulebook p. 48); Pulp gives the core
  characteristic 90 and assigns 80, 70, 60, 60, 50, 50, 40 to the other seven (Pulp Cthulhu p. 41).

The form is one box: "STR 60, CON 55, ..." (a name and a number, in any order; the Chinese names too), or eight
numbers in the order STR CON SIZ DEX APP INT POW EDU. Luck is not part of either method: it is rolled or typed as
before. Pure functions: what to show and what to refuse; the write is InvestigatorService.set_characteristics.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Dict, List, Mapping, Optional, Tuple

from cocbot.i18n import Msg
from cocbot.mechanics.derived import CHARACTERISTICS
from cocbot.mechanics.generation import QUICK_FIRE_CORE, QUICK_FIRE_OTHERS
from cocbot.rulesets import PULP

POINT_BUY = "point_buy"
QUICK_FIRE = "quick_fire"
POINT_BUY_TOTAL = 460
POINT_BUY_MIN, POINT_BUY_MAX = 15, 90
RECOMMENDED_MIN = {"INT": 40, "SIZ": 40}
QUICK_FIRE_7E: Tuple[int, ...] = (40, 50, 50, 50, 60, 60, 70, 80)

_PAIR = re.compile(r"([^\d\s,，;；:：=、]+)\s*[:：=]?\s*(\d+)")
_NUMBER = re.compile(r"\d+")


def methods_for(ruleset: str) -> Tuple[str, ...]:
    return (QUICK_FIRE,) if ruleset == PULP else (POINT_BUY, QUICK_FIRE)


def _key(token: str) -> Optional[str]:
    from cocbot.characters.check_target import stat_key_for
    key = stat_key_for(token) or token.strip().upper()
    return key if key in CHARACTERISTICS else None


def parse(text: object) -> Tuple[Dict[str, int], List[Msg]]:
    """The eight values typed in the form, and what is wrong with the text (an unknown name, a name twice, a
    characteristic missing)."""
    s = str(text or "").strip()
    values: Dict[str, int] = {}
    errors: List[Msg] = []
    pairs = _PAIR.findall(s)
    if pairs:
        for token, number in pairs:
            key = _key(token)
            if key is None:
                errors.append(Msg("sw_p_m_unknown", text=token[:20]))
            elif key in values:
                errors.append(Msg("sw_p_m_twice", key=key))
            else:
                values[key] = int(number)
    else:
        numbers = [int(n) for n in _NUMBER.findall(s)]
        if len(numbers) == len(CHARACTERISTICS):
            values = dict(zip(CHARACTERISTICS, numbers))
        elif numbers:
            errors.append(Msg("sw_p_m_count", n=len(numbers)))
    missing = [k for k in CHARACTERISTICS if k not in values]
    if missing and not errors:
        errors.append(Msg("sw_p_m_missing", keys=", ".join(missing)))
    return values, errors


def point_buy(values: Mapping[str, int]) -> Tuple[List[Msg], List[Msg], int]:
    """(refusals, notes, points left) for a point-buy assignment."""
    errors: List[Msg] = []
    notes: List[Msg] = []
    for k in CHARACTERISTICS:
        v = values.get(k)
        if v is not None and not POINT_BUY_MIN <= v <= POINT_BUY_MAX:
            errors.append(Msg("sw_p_m_range", key=k, value=v, lo=POINT_BUY_MIN, hi=POINT_BUY_MAX))
        elif v is not None and k in RECOMMENDED_MIN and v < RECOMMENDED_MIN[k]:
            notes.append(Msg("sw_p_m_low", key=k, value=v, min=RECOMMENDED_MIN[k]))
    spent = sum(values.values())
    if spent > POINT_BUY_TOTAL:
        errors.append(Msg("sw_p_m_over", spent=spent, total=POINT_BUY_TOTAL, n=spent - POINT_BUY_TOTAL))
    return errors, notes, POINT_BUY_TOTAL - spent


def quick_fire_array(ruleset: str) -> Tuple[int, ...]:
    return tuple(sorted(QUICK_FIRE_OTHERS, reverse=True)) if ruleset == PULP else tuple(sorted(QUICK_FIRE_7E, reverse=True))


def quick_fire(values: Mapping[str, int], ruleset: str, core: Optional[str]) -> List[Msg]:
    """Refusals for a quick-fire assignment: the numbers must be the book's array, each used once (Pulp: the core
    characteristic 90, the array over the other seven)."""
    errors: List[Msg] = []
    rest = dict(values)
    if ruleset == PULP:
        if not core:
            return [Msg("sw_p_m_no_core")]
        if rest.get(core) != QUICK_FIRE_CORE:
            errors.append(Msg("sw_p_m_core", key=core, value=rest.get(core), want=QUICK_FIRE_CORE))
        rest.pop(core, None)
    want = Counter(quick_fire_array(ruleset))
    if Counter(rest.values()) != want:
        errors.append(Msg("sw_p_m_array", want=", ".join(map(str, sorted(want.elements(), reverse=True))),
                          given=", ".join(map(str, sorted(rest.values(), reverse=True)))))
    return errors


def starting_text(method: str, ruleset: str, core: Optional[str], current: Mapping[str, Optional[int]]) -> str:
    """What the form holds when it opens: the characteristics as they are when all eight are filled, else a first
    assignment to change (point buy: the 460 shared out; quick fire: the array in order, Pulp's core first)."""
    if all(current.get(k) is not None for k in CHARACTERISTICS):
        values = {k: int(current[k]) for k in CHARACTERISTICS}
    elif method == POINT_BUY:
        values = dict(zip(CHARACTERISTICS, (55, 60, 60, 55, 55, 60, 55, 60)))
    else:
        order = [k for k in CHARACTERISTICS if not (ruleset == PULP and k == core)]
        values = dict(zip(order, quick_fire_array(ruleset)))
        if ruleset == PULP and core:
            values[core] = QUICK_FIRE_CORE
    return ", ".join(f"{k} {values[k]}" for k in CHARACTERISTICS if k in values)


__all__ = ["POINT_BUY", "POINT_BUY_MAX", "POINT_BUY_MIN", "POINT_BUY_TOTAL", "QUICK_FIRE", "QUICK_FIRE_7E",
           "methods_for", "parse", "point_buy", "quick_fire", "quick_fire_array", "starting_text"]
