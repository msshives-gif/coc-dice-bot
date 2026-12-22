from __future__ import annotations

import random
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import List

# Technical guards (not game rules): keep a single command from asking the
# bot to roll millions of dice.
MAX_DICE_COUNT = 100
MAX_DIE_SIDES = 1000

# Module-level RNG so tests can reseed or replace it in one place.
_rng: random.Random = random.Random()
_listener = ContextVar("dice_listener", default=None)


@contextmanager
def listen(callback):
    """Observe dice in this call only, keeping zero-based digits as rolled."""
    observer = _Observed(callback)
    token = _listener.set(observer)
    try:
        yield
    finally:
        observer.record = None
        _listener.reset(token)


class _Observed:
    def __init__(self, callback):
        self.record = callback

    def randint(self, low, high):
        face = _rng.randint(low, high)
        if self.record and _listener.get() is self:
            self.record(high - low + 1, (face,))
        return face

    def __getattr__(self, name):
        return getattr(_rng, name)


def current_rng() -> random.Random:
    """The RNG every dice function uses (the one ``set_rng`` installed), for callers that roll
    their own dice with the bot's dice source."""
    observer = _listener.get()
    return observer if observer and observer.record else _rng


def set_rng(rng: random.Random) -> None:
    """Replace the RNG used by all dice functions (used by tests)."""
    global _rng
    _rng = rng


@dataclass(frozen=True)
class D100Roll:
    value: int
    tens: int
    ones: int


def roll_d10() -> int:
    return current_rng().randint(0, 9)


def roll_dice(count: int, sides: int) -> List[int]:
    faces = [_rng.randint(1, sides) for _ in range(count)]
    if faces and (observer := _listener.get()) and observer.record:
        observer.record(sides, tuple(faces))
    return faces


def roll_d100_raw() -> D100Roll:
    tens = roll_d10()
    ones = roll_d10()
    value = tens * 10 + ones
    # 00 + 0 is read as 100
    if value == 0:
        value = 100
    return D100Roll(value=value, tens=tens, ones=ones)


_DICE_RE = re.compile(r"^\s*(\d*)d(\d+)\s*([+-]\s*\d+)?\s*$", re.IGNORECASE)


def parse_and_roll(expr: str) -> int:
    """Supports NdM+K (e.g., 2d6+1, d20, 1d100-10)."""
    m = _DICE_RE.match(expr)
    if not m:
        raise ValueError("Invalid dice expression. Use like 1d100, 2d6+1, d20.")

    n_str, sides_str, mod_str = m.groups()
    n = int(n_str) if n_str else 1
    sides = int(sides_str)
    mod = int(mod_str.replace(" ", "")) if mod_str else 0

    if n <= 0 or sides <= 0:
        raise ValueError("Dice count and sides must be positive.")
    if n > MAX_DICE_COUNT or sides > MAX_DIE_SIDES:
        raise ValueError(f"At most {MAX_DICE_COUNT} dice with up to {MAX_DIE_SIDES} sides.")

    return sum(roll_dice(n, sides)) + mod
