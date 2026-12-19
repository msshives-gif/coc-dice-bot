"""Batch fifteen C: the quick-fire skill step of a Pulp hero (Pulp Cthulhu p. 41, docs/PULP.md 1.18).

A Pulp draft whose characteristics are the quick-fire array (the core 90, the other seven the array once each:
cocbot.mechanics.methods.quick_fire) takes its skills the book's quick way, read from the draft as it is now:

* VALUES (80, 70, 70, 60, 60, 50, 50, 50, 40), each used once, go to eight of the occupation's skills and Credit
  Rating, set straight to the value whatever the skill's base. They are stored as occupation points (the value less
  the base), so the sheet, /check and Finish read them as any other points; the occupation formula's budget does
  not apply.
* Credit Rating: where the occupation's range ends below the lowest value (40), Credit Rating takes that value's
  place at a figure inside the range, and what it leaves of the 40 is shared out on top of the eight others' values
  (the book's direction; how it is checked is ours: Credit Rating is always counted as given, and the eight must
  carry the other values plus exactly that remainder).
* OTHER_SKILLS non-occupation skills get OTHER_BOOST each, as personal interest points (OTHER_SKILLS x OTHER_BOOST is
  the interest budget); the archetype's bonus points stay as for any Pulp hero.

Pure functions: what the screens show and what Review and the writers refuse.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from cocbot.i18n import Msg

VALUES: Tuple[int, ...] = (80, 70, 70, 60, 60, 50, 50, 50, 40)
OTHER_SKILLS = 5
OTHER_BOOST = 20
INTEREST_BUDGET = OTHER_SKILLS * OTHER_BOOST
CREDIT_RATING = "credit_rating"
PAGE = 41


def applies(inv, conn) -> bool:
    """Whether the draft takes the quick-fire skill step: a Pulp hero whose eight characteristics are the
    quick-fire array with its core at 90, holding no ordinary occupation or interest points (fx15c: a draft that
    holds them keeps the point budgets, and the step's screen offers the switch). Read from the draft as it is now."""
    return array(inv) and not ordinary_points(conn, inv)


def array(inv) -> bool:
    """A Pulp draft whose eight characteristics are the quick-fire array with its core at 90."""
    from cocbot.characters.models import STATUS_DRAFT
    from cocbot.mechanics import methods
    from cocbot.mechanics.derived import CHARACTERISTICS
    if not getattr(inv, "is_pulp", False) or inv.status != STATUS_DRAFT or not inv.core_characteristic:
        return False
    chars = {k: inv.characteristics.get(k) for k in CHARACTERISTICS}
    if any(v is None for v in chars.values()):
        return False
    return not methods.quick_fire({k: int(v) for k, v in chars.items()}, inv.ruleset, inv.core_characteristic)


def low_credit(credit_max: int) -> bool:
    """The occupation's Credit Rating cannot reach the lowest value: Credit Rating is set inside its range."""
    return int(credit_max) < min(VALUES)


@dataclass(frozen=True)
class Fit:
    """How the values given sit on the array."""
    given: Tuple[int, ...]          # the array values taken, highest first
    missing: Tuple[int, ...]        # the array values not given yet, highest first
    unfit: Tuple[int, ...]          # values given that take no free array value
    extra: int                      # low Credit Rating: points above the array values, on the eight
    spare: Optional[int]            # low Credit Rating: what Credit Rating leaves of its value to share (else None)
    others: int = 0                 # skills holding the +20 (filled in by the caller)


def fit(assigned: Mapping[str, int], credit_max: int) -> Fit:
    """Match the values given (skill key -> value) to the array. Each value takes the highest free array value not
    above it; with a Credit Rating range reaching 40 a value must be one of the array's exactly, and Credit Rating is
    one of the nine. With a lower range the lowest value is Credit Rating's, and the eight may sit above their array
    values by what Credit Rating leaves of it."""
    low = low_credit(credit_max)
    free = sorted(VALUES, reverse=True)
    spare: Optional[int] = None
    values = [int(v) for k, v in assigned.items() if not (low and k == CREDIT_RATING)]
    if low:
        free.remove(min(VALUES))
        spare = max(0, min(VALUES) - int(assigned.get(CREDIT_RATING, 0) or 0))
    given: List[int] = []
    unfit: List[int] = []
    extra = 0
    for v in sorted(values, reverse=True):
        slot = next((s for s in free if (s <= v if low else s == v)), None)
        if slot is None:
            unfit.append(v)
            continue
        free.remove(slot)
        given.append(slot)
        extra += v - slot
    if low:
        given.append(min(VALUES))
    return Fit(tuple(sorted(given, reverse=True)), tuple(free), tuple(unfit), extra, spare)


def problems(f: Fit, complete: bool) -> List[Msg]:
    """Refusals for a fit: values that take no free array value, more than Credit Rating leaves on the eight; with
    ``complete`` (Review and Finish), values not given yet and a remainder not shared out."""
    out: List[Msg] = []
    array = ", ".join(map(str, VALUES))
    if f.unfit:
        out.append(Msg("b15c_err_unfit", values=", ".join(map(str, f.unfit)), array=array,
                       left=", ".join(map(str, f.missing)) or "—"))
    if f.spare is not None and f.extra > f.spare:
        out.append(Msg("b15c_err_extra", extra=f.extra, spare=f.spare))
    if complete and f.missing:
        out.append(Msg("b15c_err_unassigned", values=", ".join(map(str, f.missing)), array=array))
    elif complete and f.spare is not None and f.extra < f.spare:
        out.append(Msg("b15c_err_spare", spare=f.spare, extra=f.extra))
    return out


def other_problems(rows, names: Optional[Mapping[str, str]] = None) -> List[Msg]:
    """The +20 skills (rows: cocbot.occupations.rules.SkillRow): each exactly OTHER_BOOST, never on an occupation
    skill. How many is the interest budget's business (OTHER_SKILLS x OTHER_BOOST)."""
    out: List[Msg] = []
    for r in rows:
        if not r.interest_points:
            continue
        if r.is_occupation_skill:
            out.append(Msg("b15c_err_other_occ", dict(names or {}), skill=r.key))
        elif r.interest_points != OTHER_BOOST:
            out.append(Msg("b15c_err_other_boost", dict(names or {}), skill=r.key, n=r.interest_points, boost=OTHER_BOOST))
    return out


def assigned_values(points: Mapping[str, Tuple[int, int]], bases: Mapping[str, Optional[int]],
                    credit_max: int, occ_keys: Sequence[str] = (), at_base: Sequence[str] = ()) -> Dict[str, int]:
    """skill key -> the value given, read from the occupation points held now (base + points); a low-range
    Credit Rating is always counted (its value may be 0).

    fx15c: a value equal to a skill's base adds no points, so nothing is stored for it. ``at_base``: skills given
    their base on the screen being judged. Then, read from the present state, an array value still free is counted
    as given to an occupation skill (``occ_keys``) that holds no value and already starts at it (Language (Own) at
    EDU): that skill is at the value the step would set (the bot's reading)."""
    out = {k: int(bases.get(k) or 0) + int(o) for k, (o, _) in points.items() if o}
    for k in at_base:
        if k not in out and bases.get(k) is not None:
            out[k] = int(bases[k])
    if low_credit(credit_max) and CREDIT_RATING not in out:
        out[CREDIT_RATING] = int(bases.get(CREDIT_RATING) or 0)
    if occ_keys:
        from cocbot import specializations as specs
        for m in fit(out, credit_max).missing:
            k = next((k for k in sorted(occ_keys) if k not in out and k != CREDIT_RATING and not specs.is_family(k)
                      and bases.get(k) is not None and int(bases[k]) == m), None)
            if k is not None:
                out[k] = m
    return out


def ordinary_points(conn, inv) -> bool:
    """fx15c: the draft holds occupation or interest points the quick-fire step would not have stored (it was made
    before the step existed, or its player chose the point budgets): an occupation point total that is no free
    array value (or sits on a skill outside the occupation), or interest other than +OTHER_BOOST, or more than its
    budget. (+OTHER_BOOST on an occupation skill is not counted: Review refuses it in words, and a change of
    occupation must not switch the draft's step by itself.)"""
    from cocbot.occupations import catalogue
    from cocbot.occupations.rules import occupation_skills
    from cocbot.occupations.service import creation_bases, load_picks, load_points
    points = load_points(conn, inv.id)
    if not any(o or i for o, i in points.values()):
        return False
    occ = catalogue.get(conn, inv.occupation_id) if inv.occupation_id else None
    occ_keys = set(occupation_skills(occ, load_picks(conn, inv.id))) if occ is not None else set()
    interest = [i for _, i in points.values() if i]
    if any(i != OTHER_BOOST for i in interest) or sum(interest) > INTEREST_BUDGET:
        return True
    held = {k: v for k, v in points.items() if v[0]}
    if not held:
        return False
    if occ is None or any(k not in occ_keys for k in held):
        return True
    f = fit(assigned_values(held, creation_bases(conn, inv), occ.credit_max), occ.credit_max)
    return bool(f.unfit) or (f.spare is not None and f.extra > f.spare)


def values_now(conn, inv, occ) -> Dict[str, int]:
    """skill key -> the quick-fire value each occupation skill holds now (assigned_values, with the skills that
    already start at a free value)."""
    from cocbot.occupations.rules import occupation_skills
    from cocbot.occupations.service import creation_bases, load_picks, load_points
    return assigned_values(load_points(conn, inv.id), creation_bases(conn, inv), occ.credit_max,
                           occupation_skills(occ, load_picks(conn, inv.id)))


__all__ = ["CREDIT_RATING", "Fit", "INTEREST_BUDGET", "OTHER_BOOST", "OTHER_SKILLS", "VALUES", "applies", "array",
           "assigned_values", "fit", "low_credit", "ordinary_points", "other_problems", "problems", "values_now"]
