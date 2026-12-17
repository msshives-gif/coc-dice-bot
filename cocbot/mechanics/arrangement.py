"""Rearranging rolled characteristics between the eight characteristics.

Keeper Rulebook p. 48 lists, among its optional creation methods, one where the eight results
(five on the 3D6 dice, three on the 2D6+6 dice) are placed on the characteristics as the player
likes. This fork offers that with one limit, which is the owner's house rule and not from a book
(docs/PULP.md, "Rearranging rolled characteristics"):

    a number may come to the characteristics rolled on weaker dice from stronger dice only in
    exchange for a number at least as high.

The dice are ranked 3D6 < 2D6+6 < the Pulp core dice (1D6+13). For each rank below the top one,
take the characteristics rolled on those dice or weaker ones, list what they rolled from highest
to lowest and what they would hold from highest to lowest: no entry may be higher than the roll
beside it. The groups are judged, not single slots: which characteristic of a group holds which
number never matters. A Pulp hero's core characteristic never ends below its own roll.

The same rule said as trades (tests/test_arrangement.py compares the two over every arrangement
of sample sets of rolls): two
characteristics on the same dice may always trade; across dice, the characteristic on the weaker
dice must give up a number at least as high as the one it gets. An arrangement is allowed exactly
when such trades can reach it from the dice as rolled.

The check looks at the finished arrangement, never at the trades the player made. Judging each
trade by which dice a number was rolled on and what sits in the slot at that moment can be walked
around in three trades (pinned in the tests).

The owner's sentence speaks of two pools; treating the Pulp core dice as a third rank in the same
way is this fork's reading.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Tuple

from cocbot.mechanics.derived import CHARACTERISTICS

POOL_LOW, POOL_HIGH, POOL_CORE = 0, 1, 2     # 3D6, 2D6+6, the Pulp core dice
HIGH_KEYS = ("SIZ", "INT", "EDU")


def pool(key: str, core: Optional[str] = None) -> int:
    """Rank of the dice a characteristic is rolled on; ``core`` is the Pulp core characteristic."""
    key = str(key).upper()
    if key not in CHARACTERISTICS:
        raise KeyError(key)
    if core and key == str(core).upper():
        return POOL_CORE
    return POOL_HIGH if key in HIGH_KEYS else POOL_LOW


@dataclass(frozen=True)
class Problem:
    """One group of characteristics that would hold better numbers than were rolled for it."""
    pool: int                      # the strongest dice in the group: POOL_LOW or POOL_HIGH
    keys: Tuple[str, ...]          # the group, in sheet order
    rolled: Tuple[int, ...]        # what the group rolled, highest first
    now: Tuple[int, ...]           # what it would hold, highest first


def _complete(values: Mapping[str, object], what: str) -> Dict[str, int]:
    if set(values) != set(CHARACTERISTICS):
        raise ValueError(f"{what} must have exactly the eight characteristics")
    return {k: int(values[k]) for k in CHARACTERISTICS}  # type: ignore[call-overload]


def same_values(rolls: Mapping[str, object], values: Mapping[str, object]) -> bool:
    """Whether ``values`` holds exactly the rolled numbers, in any order."""
    return sorted(_complete(rolls, "rolls").values()) == sorted(_complete(values, "values").values())


def problems(rolls: Mapping[str, object], values: Mapping[str, object],
             core: Optional[str] = None) -> List[Problem]:
    """Why ``values`` (characteristic -> number) is not an allowed arrangement of ``rolls``
    (characteristic -> the number rolled for it); empty when it is allowed. ``values`` must hold
    the rolled numbers (ValueError otherwise)."""
    rolled_all, now_all = _complete(rolls, "rolls"), _complete(values, "values")
    if sorted(rolled_all.values()) != sorted(now_all.values()):
        raise ValueError("values are not an arrangement of the rolls")
    pools = {k: pool(k, core) for k in CHARACTERISTICS}
    out: List[Problem] = []
    for limit in sorted(set(pools.values()))[:-1]:
        keys = tuple(k for k in CHARACTERISTICS if pools[k] <= limit)
        rolled = sorted((rolled_all[k] for k in keys), reverse=True)
        now = sorted((now_all[k] for k in keys), reverse=True)
        if any(n > r for n, r in zip(now, rolled)):
            out.append(Problem(limit, keys, tuple(rolled), tuple(now)))
    return out


# --- the stored record (investigators.char_rolls, migration 101) ---------------------------------

@dataclass(frozen=True)
class RollRecord:
    ruleset: str
    core: Optional[str]            # the Pulp core characteristic the dice were rolled for
    rolls: Mapping[str, int]       # characteristic -> the number rolled for it


def dump(ruleset: str, core: Optional[str], rolls: Mapping[str, object]) -> str:
    return json.dumps({"ruleset": ruleset, "core": core, "rolls": _complete(rolls, "rolls")},
                      separators=(",", ":"), sort_keys=True)


def load(text: Optional[str]) -> Optional[RollRecord]:
    """The record, or None for nothing stored or anything that is not a whole record."""
    if not text:
        return None
    try:
        raw = json.loads(text)
        core = raw["core"]
        if core is not None and core not in CHARACTERISTICS:
            return None
        rolls = raw["rolls"]
        if any(isinstance(v, bool) or not isinstance(v, int) for v in rolls.values()):
            return None
        return RollRecord(str(raw["ruleset"]), core, _complete(rolls, "rolls"))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def live_rolls(inv: object) -> Optional[Dict[str, int]]:
    """The rolls an investigator's characteristics can still be rearranged from, or None.

    They are live while the sheet still holds exactly the rolled numbers (in any order) under the
    ruleset and Pulp core characteristic they were rolled for. A value typed over a roll, a
    changed core or a changed ruleset ends it; so does anything unreadable."""
    record = load(getattr(inv, "char_rolls", None))
    if record is None:
        return None
    is_pulp = bool(getattr(inv, "is_pulp", False))
    core = getattr(inv, "core_characteristic", None) if is_pulp else None
    if record.ruleset != getattr(inv, "ruleset", None) or record.core != core:
        return None
    current = getattr(inv, "characteristics", {})
    if any(current.get(k) is None for k in CHARACTERISTICS):
        return None
    if not same_values(record.rolls, {k: current[k] for k in CHARACTERISTICS}):
        return None
    return dict(record.rolls)
