"""Call of Cthulhu percentile checks and bonus and penalty dice."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot.mechanics.checks import CheckResult, CheckRules, RAW_RULES, success_level
from cocbot.mechanics.dice import roll_d10

MAX_BONUS_PENALTY_DICE = 2  # Keeper Rulebook p. 91


@dataclass(frozen=True)
class D100BPCandidates:
    chosen: int
    candidates: List[int]          # all candidate d100 outcomes
    ones: int
    tens_candidates: List[int]     # raw tens digits rolled (0-9)


def _validate_bp(bp: int) -> int:
    bp = int(bp)
    if abs(bp) > MAX_BONUS_PENALTY_DICE:
        raise ValueError(
            f"Bonus/penalty dice must be between -{MAX_BONUS_PENALTY_DICE} and {MAX_BONUS_PENALTY_DICE}."
        )
    return bp


def roll_d100_bonus_penalty_candidates(bp: int = 0) -> D100BPCandidates:
    """
    Bonus/Penalty dice (CoC 7e RAW):
    - Roll the units die once
    - Roll (abs(bp)+1) tens dice
    - Combine each tens with the units -> candidate d100 results
    - Choose lowest candidate for bonus, highest for penalty, single for none
    """
    bp = _validate_bp(bp)
    ones = roll_d10()
    tens_candidates = [roll_d10() for _ in range(abs(bp) + 1)]
    return bp_candidates_from(ones, tens_candidates, bp)


def bp_candidates_from(ones: int, tens_candidates: List[int], bp: int) -> D100BPCandidates:
    """The candidates and the chosen result for dice already rolled: one units die and |bp|+1 tens dice
    (a fresh roll uses this, and so does a talent applied after the roll, which adds or drops a tens die)."""
    bp = _validate_bp(bp)
    if len(tens_candidates) != abs(bp) + 1:
        raise ValueError("one tens die per bonus or penalty die, plus one")
    candidates: List[int] = []
    for tens in tens_candidates:
        v = tens * 10 + ones
        if v == 0:
            v = 100
        candidates.append(v)

    if bp > 0:
        chosen = min(candidates)
    elif bp < 0:
        chosen = max(candidates)
    else:
        chosen = candidates[0]

    return D100BPCandidates(
        chosen=chosen,
        candidates=candidates,
        ones=ones,
        tens_candidates=list(tens_candidates),
    )


def roll_d100_bonus_penalty(bp: int = 0) -> int:
    """Back-compat: returns only the chosen d100 value."""
    return roll_d100_bonus_penalty_candidates(bp=bp).chosen


def d100_check(target: int, bp: int = 0, rules: CheckRules = RAW_RULES) -> CheckResult:
    roll = roll_d100_bonus_penalty(bp=bp)
    return CheckResult(roll=roll, target=int(target), level=success_level(roll, int(target), rules))


def d100_check_details(
    target: int, bp: int = 0, rules: CheckRules = RAW_RULES
) -> Tuple[CheckResult, Optional[List[int]]]:
    """Roll a check and also return bonus/penalty candidates (None when bp == 0)."""
    r = roll_d100_bonus_penalty_candidates(bp=bp)
    lvl = success_level(r.chosen, int(target), rules)
    bp_candidates = r.candidates if int(bp) != 0 else None
    return CheckResult(roll=r.chosen, target=int(target), level=lvl), bp_candidates
