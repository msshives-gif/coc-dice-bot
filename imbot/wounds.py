"""Wounds, Critical Wounds and conditions as arithmetic. W numbers identify table rulings."""
from __future__ import annotations

from typing import NamedTuple


def bonus(score):
    # p. 50. A characteristic's bonus is its tens digit.
    return None if score is None else score // 10


def maximum(strength, toughness, willpower):
    # pp. 88, 214. StrB + 2 × TghB + WilB.
    parts = (bonus(strength), bonus(toughness), bonus(willpower))
    return None if None in parts else parts[0] + 2 * parts[1] + parts[2]


def allowance(toughness):
    # pp. 88, 214. Untreated Critical Wounds beyond the Toughness Bonus mean Dying.
    return bonus(toughness)


def initiative(perception, agility):
    # p. 88. PerB + AgB.
    parts = (bonus(perception), bonus(agility))
    return None if None in parts else sum(parts)


class Hit(NamedTuple):
    wounds: int     # after the damage
    excess: int     # damage beyond the maximum, which brings a Critical Wound
    at_maximum: bool
    critical: bool  # a Critical Wound follows


def suffer(wounds, highest, damage, *, critical_hit=False):
    """Damage already reduced by Armour becomes Wounds (pp. 214–215).

    Wounds never pass the maximum. Damage beyond it is the excess; any excess, including
    every further Wound once at the maximum, causes one Critical Wound. A Critical Hit
    causes one even below the maximum, and still only one (p. 215). Only this hit's Damage
    can be excess: Wounds already above the maximum (it may have dropped) count as the maximum.
    """
    if damage < 0 or wounds < 0:
        raise ValueError("damage")
    total = min(wounds, highest) + damage
    excess = max(0, total - highest)
    after = min(total, highest)
    return Hit(after, excess, after >= highest, critical_hit or excess > 0)


def severity(face, excess):
    # pp. 214–215. 1d10 + the excess; a Critical Hit below the maximum adds nothing.
    return face + excess


def heal(wounds, amount):
    # p. 219. Healing never takes Wounds below zero.
    if amount < 0:
        raise ValueError("amount")
    return max(0, wounds - amount)


def untreated(rows):
    """Count Critical Wounds whose listed treatment is still undone (p. 215 margin, p. 356)."""
    return sum(1 for needs, treated in rows if needs and not treated)


def dying(count, limit):
    # p. 215, W29: untreated Critical Wounds above the allowance.
    return limit is not None and count > limit


def gain(current, steps):
    """The step a condition reaches when gained again (p. 356).

    The first gain is the first step; each further gain moves one step up.
    W25: at the top step it stays there, and the caller notes it.
    """
    if current is None:
        return 1
    return min(current + 1, steps)
