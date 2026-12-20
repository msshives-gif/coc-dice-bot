"""Characteristic generation for CoC 7e (Keeper Rulebook, chapter 3).

Standard (RAW) rolling method:

* STR, CON, DEX, APP, POW : 3D6 x 5
* SIZ, INT, EDU           : (2D6 + 6) x 5
* Luck                    : 3D6 x 5

Age-based characteristic adjustments and EDU improvement checks are the
Age step's (cocbot.characters.age, lane AG). Point buy and the quick-fire
arrays are cocbot.mechanics.methods (sweep P).

Pulp Cthulhu (docs/PULP.md 1.3, 1.5, 1.18): the hero's core characteristic is
(1D6+13) x 5, Luck is (2D6+6) x 5, the other characteristics are rolled as
above. Quick-fire array: 90 for the core characteristic, then
80, 70, 60, 60, 50, 50, 40 for the other seven.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from cocbot.rulesets import PULP, normalize

ROLL_FORMULAS: Dict[str, str] = {
    "STR": "3D6×5",
    "CON": "3D6×5",
    "SIZ": "(2D6+6)×5",
    "DEX": "3D6×5",
    "APP": "3D6×5",
    "INT": "(2D6+6)×5",
    "POW": "3D6×5",
    "EDU": "(2D6+6)×5",
    "LUCK": "3D6×5",
}

# Accepted range for manually entered characteristics. Rolled human values
# fall in 15-90; EDU can reach 99 through improvement. 0 is allowed because
# the rules use it (e.g. STR 0 = cannot stand).
CHARACTERISTIC_MIN = 0
CHARACTERISTIC_MAX = 99
# Batch 16 N-3: after creation, POW and SIZ may go above 99 (Keeper Rulebook p. 37: human POW can exceed 100, some humans
# exceed SIZ 99; p. 179: POW rises in play). The bot's own ceiling for both is 200: above the heaviest human the page
# lists (SIZ 180) and well past what a human's POW reaches, while keeping a sheet's numbers within three digits.
ABOVE_99 = ("POW", "SIZ")
ABOVE_99_MAX = 200


def characteristic_max(key: str, finished: bool) -> int:
    """The highest value a characteristic may be given: 99, or ABOVE_99_MAX for POW and SIZ of a finished investigator
    (creation keeps 99)."""
    return ABOVE_99_MAX if finished and str(key).upper() in ABOVE_99 else CHARACTERISTIC_MAX


def investigator_max(inv: object, key: str) -> int:
    """Fix FX16N, N-1: characteristic_max for this investigator, finished meaning ready or made from an imported sheet
    (the one reading every writer and form uses)."""
    finished = getattr(inv, "status", None) == "ready" or bool(getattr(inv, "imported_sheet", None))
    return characteristic_max(key, finished)


def characteristic_range(inv: object, key: str) -> str:
    """The range a form shows for the characteristic ("0-99", "0-200" for POW and SIZ once finished)."""
    return f"{CHARACTERISTIC_MIN}-{investigator_max(inv, key)}"
LUCK_MIN = 0
LUCK_MAX = 99

CORE_FORMULA = "(1D6+13)×5"
PULP_LUCK_FORMULA = "(2D6+6)×5"
QUICK_FIRE_CORE = 90
QUICK_FIRE_OTHERS: Tuple[int, ...] = (80, 70, 60, 60, 50, 50, 40)
_CORE_KEYS = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")


def _core_key(ruleset: str, core: Optional[str]) -> Optional[str]:
    """Validated core characteristic key (Pulp only), or None."""
    if core is None:
        return None
    if ruleset != PULP:
        raise ValueError("A core characteristic is a Pulp rule.")
    key = str(core).upper()
    if key not in _CORE_KEYS:
        raise KeyError(core)
    return key


def formulas(ruleset: str = "coc7e", core: Optional[str] = None) -> Dict[str, str]:
    """Roll formula per key (STR..EDU, LUCK) under ``ruleset``, for display."""
    ruleset = normalize(ruleset)
    out = dict(ROLL_FORMULAS)
    if ruleset == PULP:
        out["LUCK"] = PULP_LUCK_FORMULA
        key = _core_key(ruleset, core)
        if key:
            out[key] = CORE_FORMULA
    return out


def _nd6(rng: random.Random, n: int) -> int:
    return sum(rng.randint(1, 6) for _ in range(n))


def roll_characteristic(key: str, rng: Optional[random.Random] = None, *, ruleset: str = "coc7e",
                        core: bool = False) -> int:
    rng = rng or random.Random()
    key = key.upper()
    ruleset = normalize(ruleset)
    if core:
        _core_key(ruleset, key)
        return (_nd6(rng, 1) + 13) * 5
    if key == "LUCK" and ruleset == PULP:
        return (_nd6(rng, 2) + 6) * 5
    if key in ("SIZ", "INT", "EDU"):
        return (_nd6(rng, 2) + 6) * 5
    if key in ("STR", "CON", "DEX", "APP", "POW", "LUCK"):
        return _nd6(rng, 3) * 5
    raise KeyError(key)


@dataclass(frozen=True)
class RolledCharacteristics:
    values: Dict[str, int]  # keys: STR..EDU and LUCK


def roll_all(rng: Optional[random.Random] = None, *, ruleset: str = "coc7e",
             core: Optional[str] = None) -> RolledCharacteristics:
    """Roll STR..EDU and LUCK in ``ROLL_FORMULAS`` order (one rng sequence)."""
    rng = rng or random.Random()
    ruleset = normalize(ruleset)
    core_key = _core_key(ruleset, core)
    return RolledCharacteristics({k: roll_characteristic(k, rng, ruleset=ruleset, core=k == core_key)
                                  for k in ROLL_FORMULAS})
