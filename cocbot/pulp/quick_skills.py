"""Batch fifteen C: the quick-fire skill step of a Pulp hero (Pulp Cthulhu p. 41, docs/PULP.md 1.18).

A Pulp draft whose characteristics are the quick-fire array (the core 90, the other seven the array once each:
cocbot.mechanics.methods.quick_fire) and whose step is the quick-fire one (applies) takes its skills the book's quick
way:

* VALUES (80, 70, 70, 60, 60, 50, 50, 50, 40), each used once, go to eight of the occupation's skills and Credit
  Rating, set straight to the value whatever the skill's base. They are stored as occupation points (the value less
  the base), so the sheet, /check and Finish read them as any other points; the occupation formula's budget does
  not apply. Fix FX16 D: a value given to a skill that starts at or above it adds no points, so it is stored on its
  own (held_values, migration 141) and reads back as given.
* Credit Rating: where the occupation's range ends below the lowest value (40), Credit Rating takes that value's
  place at a figure inside the range, and what it leaves of the 40 is shared out on top of the eight others' values
  (the book's direction; how it is checked is ours: Credit Rating is always counted as given, and the eight must
  carry the other values plus exactly that remainder).
* OTHER_SKILLS non-occupation skills get OTHER_BOOST each, as personal interest points (OTHER_SKILLS x OTHER_BOOST is
  the interest budget); the archetype's bonus points stay as for any Pulp hero.

Lane B16 P2: a standard 7e draft made by quick fire (Keeper Rulebook p. 48, Investigator Handbook p. 60) takes the same
step with that book's numbers (STANDARD: nine values 70, 60, 60, 50, 50, 50, 40, 40, 40 and four other skills at +20;
no archetype). Its characteristics are judged as they were before the Age step changed them (the book applies age
after the quick-fire characteristics), read back from the Age step's own record. ``method`` gives a draft's numbers.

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


@dataclass(frozen=True)
class Method:
    """Lane B16 P2: one book's quick-fire skill numbers."""
    values: Tuple[int, ...]
    others: int                     # skills outside the occupation raised by boost each
    boost: int
    book: str                       # i18n code naming the book and page
    archetype: bool                 # archetype points as well (Pulp)

    @property
    def interest_budget(self) -> int:
        return self.others * self.boost

    @property
    def array(self) -> str:
        return ", ".join(map(str, self.values))

    def params(self) -> Dict[str, object]:
        """What the step's strings name: the book, the number of other skills, the boost."""
        return {"book": Msg(self.book), "others": self.others, "boost": self.boost}


PULP_METHOD = Method(VALUES, OTHER_SKILLS, OTHER_BOOST, "b16p2_qf_book_pulp", True)
STANDARD = Method((70, 60, 60, 50, 50, 50, 40, 40, 40), 4, 20, "b16p2_qf_book_7e", False)


def method(inv) -> Method:
    return PULP_METHOD if getattr(inv, "is_pulp", False) else STANDARD


def applies(inv, conn) -> bool:
    """Whether the draft takes the quick-fire skill step: a Pulp hero whose eight characteristics are the
    quick-fire array with its core at 90 (lane B16 P2: or a standard draft on its own array, before age), and whose step is the quick-fire one. fx15x, X-4: the step is a stored choice
    (Investigator.quick_skills, migration 134), written by the switch and by every write of skill points (the step the
    screen showed when it was made: CreationService._hold_skill_mode), never inferred from the points' shape. A draft
    no point was ever written for (None) takes the step while it holds no occupation or interest points at all (the
    bot's reading: a fresh draft on the array is a quick-fire hero; its first point write fixes the step)."""
    if not array(inv):
        return False
    held = getattr(inv, "quick_skills", None)
    if held is not None:
        return bool(held)
    from cocbot.occupations.service import load_points
    return not any(o or i for o, i in load_points(conn, inv.id).values())


def array(inv) -> bool:
    """A Pulp draft whose eight characteristics are the quick-fire array with its core at 90; lane B16 P2: a
    standard 7e draft whose eight characteristics, as they were before the Age step, are the standard array."""
    from cocbot.characters.models import STATUS_DRAFT
    from cocbot.mechanics import methods
    from cocbot.mechanics.derived import CHARACTERISTICS
    if inv.status != STATUS_DRAFT:
        return False
    pulp = getattr(inv, "is_pulp", False)
    if pulp and not inv.core_characteristic:
        return False
    chars = {k: inv.characteristics.get(k) for k in CHARACTERISTICS}
    if any(v is None for v in chars.values()):
        return False
    chars = {k: int(v) for k, v in chars.items()}
    if not pulp:
        chars = before_age(inv, chars)
    return not methods.quick_fire(chars, inv.ruleset, inv.core_characteristic if pulp else None)


def before_age(inv, chars: Mapping[str, int]) -> Dict[str, int]:
    """Lane B16 P2: a standard draft's characteristics as they were before an applied Age step (the step's own undo
    of its record, read from the values now); as they are otherwise."""
    from cocbot.characters import age as age_rules
    from cocbot.characters.models import CHAR_COLUMNS
    rec = age_rules.record(inv)
    if rec is None or rec.get("state") != age_rules.APPLIED:
        return dict(chars)
    undo = age_rules.undo_changes(inv, rec)
    return {k: int(undo.get(CHAR_COLUMNS[k], v)) for k, v in chars.items()}


def low_credit(credit_max: int, values: Sequence[int] = VALUES) -> bool:
    """The occupation's Credit Rating cannot reach the lowest value: Credit Rating is set inside its range."""
    return int(credit_max) < min(values)


@dataclass(frozen=True)
class Fit:
    """How the values given sit on the array."""
    given: Tuple[int, ...]          # the array values taken, highest first
    missing: Tuple[int, ...]        # the array values not given yet, highest first
    unfit: Tuple[int, ...]          # values given that take no free array value
    extra: int                      # low Credit Rating: points above the array values, on the eight
    spare: Optional[int]            # low Credit Rating: what Credit Rating leaves of its value to share (else None)
    others: int = 0                 # skills holding the +20 (filled in by the caller)
    method: Optional["Method"] = None   # lane B16 P2: the numbers judged against (None: Pulp's)
    left_out: Tuple[str, ...] = ()  # fix FX16 D: occupation skills that can take no value (left_out): as many values may stay

    @property
    def owed(self) -> Tuple[int, ...]:
        """The values still to give that Review asks for: none while no more are missing than skills left out."""
        return self.missing if len(self.missing) > len(self.left_out) else ()


def fit(assigned: Mapping[str, int], credit_max: int, m: Optional[Method] = None,
        left_out: Sequence[str] = ()) -> Fit:
    """Match the values given (skill key -> value) to the array. Each value takes the highest free array value not
    above it; with a Credit Rating range reaching 40 a value must be one of the array's exactly, and Credit Rating is
    one of the nine. With a lower range the lowest value is Credit Rating's, and the eight may sit above their array
    values by what Credit Rating leaves of it."""
    m = m or PULP_METHOD
    VALUES = m.values                   # lane B16 P2: the draft's book's
    low = low_credit(credit_max, VALUES)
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
    return Fit(tuple(sorted(given, reverse=True)), tuple(free), tuple(unfit), extra, spare, method=m,
               left_out=tuple(left_out))


def problems(f: Fit, complete: bool) -> List[Msg]:
    """Refusals for a fit: values that take no free array value, more than Credit Rating leaves on the eight; with
    ``complete`` (Review and Finish), values not given yet and a remainder not shared out."""
    out: List[Msg] = []
    m = f.method or PULP_METHOD
    array = m.array
    if f.unfit:
        out.append(Msg("b15c_err_unfit", values=", ".join(map(str, f.unfit)), array=array,
                       left=", ".join(map(str, f.missing)) or "—", book=Msg(m.book)))
    if f.spare is not None and f.extra > f.spare:
        out.append(Msg("b15c_err_extra", extra=f.extra, spare=f.spare))
    if complete and f.owed and f.left_out:          # fix FX16 D
        out.append(Msg("fx16d_err_unassigned", values=", ".join(map(str, f.missing)), n=len(f.left_out),
                       more=len(f.missing) - len(f.left_out)))
    elif complete and f.owed:
        out.append(Msg("b15c_err_unassigned", values=", ".join(map(str, f.missing)), array=array, book=Msg(m.book)))
    elif complete and f.spare is not None and f.extra < f.spare:
        out.append(Msg("b15c_err_spare", spare=f.spare, extra=f.extra))
    return out


def other_problems(rows, names: Optional[Mapping[str, str]] = None, m: Optional[Method] = None) -> List[Msg]:
    """The +20 skills (rows: cocbot.occupations.rules.SkillRow): each exactly OTHER_BOOST, never on an occupation
    skill. How many is the interest budget's business (OTHER_SKILLS x OTHER_BOOST)."""
    out: List[Msg] = []
    m = m or PULP_METHOD
    for r in rows:
        if not r.interest_points:
            continue
        if r.is_occupation_skill:
            out.append(Msg("b15c_err_other_occ", dict(names or {}), skill=r.key, others=m.others))
        elif r.interest_points != m.boost:
            out.append(Msg("b15c_err_other_boost", dict(names or {}), skill=r.key, n=r.interest_points, boost=m.boost,
                           others=m.others))
    return out


def assigned_values(points: Mapping[str, Tuple[int, int]], bases: Mapping[str, Optional[int]],
                    credit_max: int, occ_keys: Sequence[str] = (), held: Optional[Mapping[str, int]] = None,
                    meth: Optional[Method] = None) -> Dict[str, int]:
    """skill key -> the value given, read from the occupation points held now (base + points); a low-range
    Credit Rating is always counted (its value may be 0).

    fx15c: a value equal to a skill's base adds no points, and lane B16 P2: one below it keeps the base, so the points
    cannot say which value such a skill took. fx16d: ``held``, the values the player gave those skills, as stored
    (held_values) or as on the screen being judged. Then, for a draft saved before those were stored, an array value
    still free is counted as given to an occupation skill (``occ_keys``) that holds no value and already starts at it
    or above it (Language (Own) at EDU 90 takes the 80): that skill keeps its own value (the bot's reading; lane B16
    P2: the one starting lowest of those that can take it)."""
    out = {k: int(bases.get(k) or 0) + int(o) for k, (o, _) in points.items() if o}
    held = dict(held or {})
    for k, v in held.items():
        if k not in out and v:
            out[k] = int(v)
    meth = meth or PULP_METHOD
    if low_credit(credit_max, meth.values) and CREDIT_RATING not in out:
        out[CREDIT_RATING] = int(bases.get(CREDIT_RATING) or 0)
    if occ_keys:
        from cocbot import specializations as specs
        for want in fit(out, credit_max, meth).missing:
            free = [k for k in sorted(occ_keys) if k not in out and k not in held and k != CREDIT_RATING   # fx16d: 0 typed
                    and not specs.is_family(k)
                    and bases.get(k) is not None and int(bases[k]) >= want]
            if free:
                out[min(free, key=lambda k: int(bases[k]))] = want
    return out


def left_out(conn, inv, occ_keys: Sequence[str]) -> Tuple[str, ...]:
    """Fix FX16 D: the occupation's skills that can take no quick-fire value: modern-only ones while the campaign's
    modern-game switch is off (cocbot.campaigns.modern; Hacker and Computer Programmer have Computer Use and
    Electronics as fixed skills). The step leaves them out, and as many values may stay ungiven (the bot's reading)."""
    from cocbot.campaigns import modern
    gone = modern.hidden(conn, inv)
    return tuple(k for k in dict.fromkeys(occ_keys) if k in gone and k != CREDIT_RATING)


def held_values(conn, inv, points: Mapping[str, Tuple[int, int]], bases: Mapping[str, Optional[int]],
                occ_keys: Sequence[str]) -> Dict[str, int]:
    """fx16d: skill key -> the value the player gave an occupation skill that starts at or above it (no points hold
    it: investigator_quick_values, migration 141), 0 for one the player gave no value (it is not then counted as
    taking a value it starts at), for each row that still fits the draft: the skill is still one of the occupation's,
    holds no occupation points, and its base has not dropped below the value."""
    from cocbot import specializations as specs
    keys = set(occ_keys)
    out: Dict[str, int] = {}
    for k, v in conn.execute("SELECT skill_key, value FROM investigator_quick_values WHERE investigator_id=?",
                             (inv.id,)):
        base = bases.get(k)
        if (k in keys and k != CREDIT_RATING and not specs.is_family(k) and base is not None
                and not points.get(k, (0, 0))[0] and int(v) <= int(base)):
            out[k] = int(v)
    return out


def kept_above(conn, inv, occ) -> List[Tuple[str, int, int]]:
    """Lane B16 P2: (skill key, the value given, its base) for each occupation skill given a value below the base it
    starts at: it keeps the base (assigned_values)."""
    from cocbot.occupations.service import creation_bases
    bases = creation_bases(conn, inv)
    return [(k, v, int(bases[k])) for k, v in values_now(conn, inv, occ).items()
            if bases.get(k) is not None and int(bases[k]) > v]


def values_now(conn, inv, occ) -> Dict[str, int]:
    """skill key -> the quick-fire value each occupation skill holds now (assigned_values, with the skills that
    already start at a free value)."""
    from cocbot.occupations.rules import occupation_skills
    from cocbot.occupations.service import creation_bases, load_picks, load_points
    points, bases = load_points(conn, inv.id), creation_bases(conn, inv)
    keys = occupation_skills(occ, load_picks(conn, inv.id))
    return assigned_values(points, bases, occ.credit_max, keys, held_values(conn, inv, points, bases, keys),
                           meth=method(inv))


__all__ = ["CREDIT_RATING", "Fit", "INTEREST_BUDGET", "Method", "OTHER_BOOST", "OTHER_SKILLS", "PULP_METHOD", "STANDARD",
           "VALUES", "applies", "array", "assigned_values", "before_age", "method", "fit", "held_values", "kept_above", "left_out", "low_credit", "other_problems", "problems", "values_now"]
