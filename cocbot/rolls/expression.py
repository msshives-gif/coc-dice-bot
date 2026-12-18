"""Lane Rd: /roll's sums of terms (`1d3+1d4`, `1D10+1D6+2`, `1d8+db`), rolled term by term.

`/roll` still tries `cocbot.mechanics.dice.parse_and_roll` first, so an expression it accepted before (`NdM+K`) keeps
its old one-line total; only an expression that parser refuses comes here. The parser here is /roll's own: nothing else
calls it (`/check` reads no dice expression; the Sanity loss of lane Rs3 has its own parser).

A term is dice (`d6`, `2d6`, any case), a whole number, or `db`: the rolling investigator's damage bonus
(`damage_bonus_and_build`), a number or dice, possibly negative. Half a damage bonus (`db/2`) is not offered: nothing in
the code or the docs says how half of a dice bonus is rolled.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot.i18n import Msg, render
from cocbot.mechanics import dice

MAX_TERMS = 10                 # a technical guard, as dice.MAX_DICE_COUNT is
MAX_NUMBER = 100000            # a whole-number term
MAX_TEXT = 200

_TERM = re.compile(r"\s*([+-])\s*(?:(\d*)d(\d+)|(\d+)|(db))\s*", re.IGNORECASE)
_DB = re.compile(r"^([+-]?)(?:(\d+)d(\d+)|(\d+))$", re.IGNORECASE)


class ExpressionError(ValueError):
    """An expression /roll cannot roll; ``msg`` renders the reason in any language."""

    def __init__(self, msg: Msg):
        super().__init__(str(msg))
        self.msg = msg


@dataclass(frozen=True)
class Term:
    sign: int                  # +1 or -1
    kind: str                  # "dice" | "number" | "db"
    count: int = 0
    sides: int = 0
    value: int = 0
    typed_count: bool = True   # `2d6` (True) or `d6` (False), for the display


@dataclass(frozen=True)
class RolledTerm:
    term: Term
    shown: str                 # `1d8 [5]`, `2`, `DB 1d4 [3]`, `DB -1` (no sign: the line puts it in front)
    total: int                 # signed


def _limits() -> Msg:
    return Msg("rd_limits", terms=MAX_TERMS, dice=dice.MAX_DICE_COUNT, sides=dice.MAX_DIE_SIDES, number=MAX_NUMBER)


def parse(expr: str) -> List[Term]:
    """The terms of ``expr``; ExpressionError when it is not a sum of terms or passes a limit."""
    text = str(expr or "").strip()
    if not text or len(text) > MAX_TEXT:
        raise ExpressionError(Msg("rd_invalid"))
    if text[0] not in "+-":
        text = "+" + text
    terms: List[Term] = []
    pos = 0
    while pos < len(text):
        m = _TERM.match(text, pos)
        if not m or m.end() == pos:
            raise ExpressionError(Msg("rd_invalid"))
        pos = m.end()
        sign = -1 if m.group(1) == "-" else 1
        if m.group(3) is not None:
            count = int(m.group(2)) if m.group(2) else 1
            terms.append(Term(sign, "dice", count=count, sides=int(m.group(3)), typed_count=bool(m.group(2))))
        elif m.group(4) is not None:
            if len(m.group(4)) > 6 or int(m.group(4)) > MAX_NUMBER:
                raise ExpressionError(_limits())
            terms.append(Term(sign, "number", value=int(m.group(4))))
        else:
            terms.append(Term(sign, "db"))
    if len(terms) > MAX_TERMS:
        raise ExpressionError(_limits())
    for t in terms:
        if t.kind == "dice" and (t.count <= 0 or t.sides <= 0):
            raise ExpressionError(Msg("rd_invalid"))
    _check_dice(terms)
    return terms


def _check_dice(terms: List[Term]) -> None:
    """Today's limits: each dice term at most MAX_DICE_COUNT dice of at most MAX_DIE_SIDES sides, and (new) at most
    MAX_DICE_COUNT dice in the whole expression."""
    dice_terms = [t for t in terms if t.kind == "dice"]
    if any(t.count > dice.MAX_DICE_COUNT or t.sides > dice.MAX_DIE_SIDES for t in dice_terms) \
            or sum(t.count for t in dice_terms) > dice.MAX_DICE_COUNT:
        raise ExpressionError(_limits())


def needs_damage_bonus(terms: List[Term]) -> bool:
    return any(t.kind == "db" for t in terms)


def damage_bonus_of(inv) -> Optional[str]:
    """The investigator's damage bonus as the sheet shows it (`+1D4`, `-1`, `0`); None without STR or SIZ."""
    if inv is None:
        return None
    return inv.derived().damage_bonus


def _db_parts(db: str) -> Tuple[int, int, int, int]:
    """(sign, count, sides, number) of a damage bonus: `+1D4` is (1, 1, 4, 0), `-1` is (-1, 0, 0, 1)."""
    m = _DB.match(str(db).strip())
    if not m:
        raise ValueError(f"unreadable damage bonus {db!r}")
    sign = -1 if m.group(1) == "-" else 1
    if m.group(2) is not None:
        return sign, int(m.group(2)), int(m.group(3)), 0
    return sign, 0, 0, int(m.group(4))


def roll(terms: List[Term], damage_bonus: Optional[str], lang: str) -> Tuple[List[RolledTerm], int]:
    """Roll every term in order (the dice from cocbot.mechanics.dice); (the terms as shown, the total)."""
    out: List[RolledTerm] = []
    db_label = render("rd_db", "en" if lang == "both" else lang)     # the line is one line in both languages
    for t in terms:
        if t.kind == "dice":
            rolled = dice.roll_dice(t.count, t.sides)
            name = f"{t.count}d{t.sides}" if t.typed_count else f"d{t.sides}"
            out.append(RolledTerm(t, f"{name} [{', '.join(map(str, rolled))}]", t.sign * sum(rolled)))
        elif t.kind == "number":
            out.append(RolledTerm(t, str(t.value), t.sign * t.value))
        else:
            s, count, sides, number = _db_parts(damage_bonus)
            if count:
                rolled = dice.roll_dice(count, sides)
                shown = f"{db_label} {'-' if s < 0 else ''}{count}d{sides} [{', '.join(map(str, rolled))}]"
                out.append(RolledTerm(t, shown, t.sign * s * sum(rolled)))
            else:
                shown = f"{db_label} {'-' if s < 0 and number else ''}{number}"
                out.append(RolledTerm(t, shown, t.sign * s * number))
    return out, sum(r.total for r in out)


def line(expr: str, rolled: List[RolledTerm], total: int, lang: str) -> str:
    """The line, like ``🎲 1d8+db → 1d8 [5] + DB 1d4 [3] = **8**`` (a negative total as rolled: the Keeper decides the minimum)."""
    parts = []
    for i, r in enumerate(rolled):
        if i == 0:
            parts.append(("-" if r.term.sign < 0 else "") + r.shown)
        else:
            parts.append(("- " if r.term.sign < 0 else "+ ") + r.shown)
    return render("rd_result", lang, expr=expr, terms=" ".join(parts), total=total)
