"""Percentiles, comparisons and point accounting. R numbers identify table rulings."""
from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple


VERSION = 1
# Add a new switch here with the behaviour in effect before its introduction.
ORIGINAL = {
    "R1": True,   # Protect automatic results
    "R2": "truncate",
    "R3": "sequential",
    "R5": False,  # Ordinary doubles use attack remarks
    "R6": True,   # Conditional reminder for manifestation
    "R7": True,   # Prefer passing zero
    "R8": True,   # Compare modified scores
    "R9": True,   # A defeat qualifies even on a pass
    "R11": None,  # No purchase ceiling
    "R12": None,
    "R13": 1,     # Rerolls
    "R14": True,  # Carry adjustments forward
    "R15": False, # Reverse a selected number
    "R16": True,  # Permit buying levels on a selection
    "R17": True,  # Selection ends replacements
    "R18": False, # Combine selection and purchases at start
    "R19": True,  # Burn requires available ordinary Fate
    "R20": False, # Extra may fund a burn
    "R21": "choice",
    "R24": 1800,  # Seconds since latest throw or selection
    "R25": 1800,  # Seconds since opening
    "R27": True,  # Session leaves current offers available
}


# Keep ORIGINAL fixed for records without snapshots. Change defaults here.
PROFILE = ORIGINAL.copy()


def advanced(score, steps):
    # pp. 90–92. Apply once at each tier.
    if not 0 <= steps <= 4:
        raise ValueError("advances")
    return None if score is None else score + 5 * steps


def percentile(tens, units):
    # p. 7. The thrower supplies faces 1..10.
    return (tens % 10) * 10 + units % 10 or 100


def reverse(number):
    return percentile(number % 10, number // 10)  # p. 191


def spare(net):
    # p. 189. The first surviving source controls digit order.
    return max(0, net - 1) + min(0, net + 1)


def tens(value, profile=PROFILE):
    # p. 187, R2
    if value < 0 and profile["R2"] == "truncate":
        return -((-value) // 10)
    return value // 10


class Level(NamedTuple):
    score: int
    passed: bool

    @property
    def side(self):
        return "+" if self.passed else "-"

    @property
    def n(self):
        return abs(self.score)

    def __str__(self):
        return self.side + str(self.n)


def base_level(target, number, profile=PROFILE):
    # pp. 185–188. Keep a separate sign even when the difference vanishes.
    if number >= 96 and target >= 96:
        return Level(0, False)
    if number <= 5 and target < 5:
        return Level(0, True)
    return Level(tens(target, profile) - tens(number, profile), number <= 5 or (number < 96 and number <= target))


def adjust(level, delta, number, profile=PROFILE):
    # pp. 187–188, R1 and R4
    # R4 would need a separate input to distinguish cancellation from no change.
    if not delta:
        return level
    value = level.score + delta
    if profile["R1"]:
        if number >= 96:
            return Level(min(value, 0), False)
        if number <= 5:
            return Level(max(value, 0), True)
    return Level(value, value >= 0)


def adjustments(base, number, typed, bought, profile=PROFILE):
    # pp. 187, 191, 220. R3
    if profile["R3"] != "sequential":
        return adjust(base, typed + bought, number, profile)
    level = adjust(base, typed, number, profile)
    for _ in range(bought):
        level = adjust(level, 1, number, profile)
    return level


def combat_word(kind, passed, profile=PROFILE):
    # pp. 162, 188, 213. R5 and R6
    if kind == "ordinary" and not profile["R5"]:
        return None
    if kind == "manifesting" and not profile["R6"]:
        return None
    return "critical" if passed else "fumble"


@dataclass(frozen=True)
class Inputs:
    value: int
    difficulty: int = 0
    modifier: int = 0
    advantage: int = 0
    disadvantage: int = 0
    kind: str = "ordinary"
    no_spend: bool = False
    difficulty_name: str = ""


@dataclass(frozen=True)
class Reading:
    inputs: Inputs
    target: int
    spare: int
    thrown: int | None
    number: int
    read: str
    band: str | None
    base: Level
    final: Level
    typed: int
    bought: int
    double: bool
    fumble: bool
    combat_word: str | None
    chosen: int | None
    profile: dict
    location: str = ""
    limits: dict | None = None

    @property
    def added(self):
        initial = (("typed", self.typed),) if self.typed else ()
        return initial + (("fate", 1),) * self.bought


def restricted(level, number, limits):
    """Apply the same final restrictions to a reading and a prospective purchase (pp. 187, 220, 356–357)."""
    if not limits:
        return level
    if level.passed and (limits.get("fail") or ("limit" in limits and number > limits["limit"])):
        return Level(0, False)
    if "cap" in limits and level.score > limits["cap"]:
        return Level(limits["cap"], level.passed)
    return level


def evaluate(inputs, thrown, *, chosen=None, kept=False, typed=0, bought=0, profile=PROFILE, limits=None):
    # pp. 186–191, 220. Modifiers affect the target, purchases affect levels.
    net = inputs.advantage - inputs.disadvantage
    extra = spare(net)
    target = inputs.value + inputs.difficulty + inputs.modifier + 10 * extra
    original = chosen if chosen is not None else thrown
    if type(original) is not int or not 1 <= original <= 100:
        raise ValueError("percentile")
    number = original
    mode = "chosen" if chosen is not None else "dice"
    if chosen is None or (net < 0 and profile["R15"]):
        other = reverse(original)
        if net > 0 and other < original and kept:
            mode = "kept"
        elif (net > 0 and other < original) or (net < 0 and other > original):
            number = other
            mode = "reversed"
    base = base_level(target, number, profile)
    final = restricted(adjustments(base, number, typed, bought, profile), number, limits)
    double = number == reverse(number)
    band = "low" if number <= 5 else "high" if number >= 96 else None
    return Reading(inputs, target, extra, thrown, number, mode, band, base, final, typed, bought,
                   double, number in (99, 100), combat_word(inputs.kind, final.passed, profile) if double else None,
                   chosen, profile.copy(), limits=limits)


def compare(left, right, promised, profile=PROFILE):
    # pp. 190, 213, 220. R7, R8, R10
    difference = left.final.score - right.final.score
    # R10 cancels competing claims. Giving priority to the later burn needs their order.
    if len(promised) == 1:
        side = promised[-1]
        return side, "promise", max(1, difference if side == "first" else -difference)
    if difference:
        return ("first" if difference > 0 else "second"), "levels", abs(difference)
    if profile["R7"] and left.final.passed != right.final.passed:
        return ("first" if left.final.passed else "second"), "zero", 0
    a, b = (left.target, right.target) if profile["R8"] else (left.inputs.value, right.inputs.value)
    if a != b:
        return ("first" if a > b else "second"), ("skill" if profile["R8"] else "value"), 0
    return "gm", "tie", None


class Fate(NamedTuple):
    total: int
    now: int
    extra: int

    def after_burn(self):
        # pp. 220, 233. R22 includes temporary increases in the same pool.
        # Excluding them would require tracking their origin.
        return Fate(self.total-1, max(0, self.now-1), self.extra)

    def correct(self, total, now, extra):
        # pp. 222–223, 233. R23 leaves expiry to the player's edit.
        # Automatic expiry would need a mission boundary.
        if min(total, now, extra) < 0:
            raise ValueError("negative balance")
        return Fate(total, min(now, total), extra)

    def session(self):
        # pp. 220, 230. R27
        return Fate(self.total, self.total, self.extra)

    def sources(self, profile=PROFILE):
        # pp. 220, 230. R21
        available = tuple(key for key in ("now", "extra") if getattr(self, key))
        return available if profile["R21"] == "choice" else available[:1]

    def pay(self, source, profile=PROFILE):
        # pp. 220, 230, 233. R19–22
        if source == "burn":
            if self.total and (self.now or not profile["R19"]):
                return self.after_burn()
            if profile["R20"] and self.extra:
                return self.pay("extra", profile)
        elif source == "now" and self.now:
            return self._replace(now=self.now-1)
        elif source == "extra" and self.extra:
            return self._replace(extra=self.extra-1)
        raise ValueError("unavailable point")


def allowed(count, ruling, profile=PROFILE):
    limit = profile[ruling]
    return limit is None or count <= limit


def can_buy(reading, profile=PROFILE):
    # p. 220. R12, R16 and R1
    return (not (reading.limits and reading.limits.get("fail"))
            and (reading.chosen is None or profile["R16"])
            and allowed(reading.bought+1, "R12", profile)
            and restricted(adjustments(reading.base, reading.number, reading.typed, reading.bought+1, profile),
                           reading.number, reading.limits) != reading.final)


def may_replace_choice(choice, profile=PROFILE):
    return choice is None or not profile["R17"]


def can_replace(result, profile=PROFILE):
    # pp. 190, 220. R9 and R17. The journal has already assigned losses.
    failed = result.counts_as_failed if profile["R9"] else not result.passed
    return failed and may_replace_choice(result.detail.chosen, profile)
