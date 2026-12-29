"""Sums of dice, whole numbers and game-supplied terms for /roll and typed damage."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Mapping, Tuple

from engine import launch
from engine.game import resolve
from engine.text.i18n import Msg, default_lang, render
from engine.rolling import dice

MAX_TERMS = 10                 # a technical guard, as dice.MAX_DICE_COUNT is
MAX_NUMBER = 100000            # a whole-number term
MAX_TEXT = 200

_TERM = re.compile(r"\s*([+-])\s*(?:(\d*)d(\d+)|(\d+)|([^\W\d_]+))\s*", re.IGNORECASE)


class ExpressionError(ValueError):
    """An expression /roll cannot roll; ``msg`` renders the reason in any language."""

    def __init__(self, msg: Msg):
        super().__init__(str(msg))
        self.msg = msg


@dataclass(frozen=True)
class NamedTerm:
    """A label key and one signed number or dice term, or the reason it is unavailable."""
    label: str
    value: str = ""
    refusal: Msg | None = None


def named_terms(character=None) -> dict[str, NamedTerm]:
    provider = launch.current().dice_terms
    return resolve(provider)(character) if provider else {}


@dataclass(frozen=True)
class Term:
    sign: int                  # +1 or -1
    kind: str                  # "dice" | "number" | "named"
    count: int = 0
    sides: int = 0
    value: int = 0
    word: str = ""
    typed_count: bool = True   # `2d6` (True) or `d6` (False), for the display


@dataclass(frozen=True)
class RolledTerm:
    term: Term
    shown: str                 # the line puts the outer sign in front
    total: int                 # signed


def _limits() -> Msg:
    return Msg("rd_limits", terms=MAX_TERMS, dice=dice.MAX_DICE_COUNT, sides=dice.MAX_DIE_SIDES, number=MAX_NUMBER)


def parse(expr: str, named: Mapping[str, NamedTerm]) -> List[Term]:
    """The terms of ``expr``; ExpressionError when it is not a sum of terms or passes a limit."""
    text = str(expr or "").strip()
    if len(text) > MAX_TEXT:
        raise ExpressionError(Msg("rd_too_long", limit=MAX_TEXT))
    if not text:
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
            word = m.group(5).casefold()
            if word not in named:
                raise ExpressionError(Msg("rd_invalid"))
            terms.append(Term(sign, "named", word=word))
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


def needs_character(terms: List[Term]) -> bool:
    return any(t.word for t in terms)


def _parts(term: NamedTerm) -> Tuple[int, int, int, int]:
    """Read the sign, count, sides and number before drawing any dice."""
    if term.refusal is not None:
        raise ExpressionError(term.refusal)
    # A value is a single signed term. It cannot refer to another sheet term.
    parts = parse(term.value, {})
    if len(parts) != 1:
        raise ExpressionError(Msg("rd_invalid"))
    part = parts[0]
    return part.sign, part.count, part.sides, part.value


def roll(terms: List[Term], named: Mapping[str, NamedTerm], lang: str) -> Tuple[List[RolledTerm], int]:
    """Roll every term in order with engine.rolling.dice and return the terms as shown and the total."""
    out: List[RolledTerm] = []
    # As before, a sheet term doesn't consume the typed expression's dice allowance.
    values = {t.word: _parts(named[t.word]) for t in terms if t.word}
    for t in terms:
        if t.kind == "dice":
            rolled = dice.roll_dice(t.count, t.sides)
            name = f"{t.count}d{t.sides}" if t.typed_count else f"d{t.sides}"
            out.append(RolledTerm(t, f"{name} [{', '.join(map(str, rolled))}]", t.sign * sum(rolled)))
        elif t.kind == "number":
            out.append(RolledTerm(t, str(t.value), t.sign * t.value))
        else:
            label = render(named[t.word].label, default_lang() if lang == "both" else lang)
            s, count, sides, number = values[t.word]
            if count:
                rolled = dice.roll_dice(count, sides)
                shown = f"{label} {'-' if s < 0 else ''}{count}d{sides} [{', '.join(map(str, rolled))}]"
                out.append(RolledTerm(t, shown, t.sign * s * sum(rolled)))
            else:
                shown = f"{label} {'-' if s < 0 and number else ''}{number}"
                out.append(RolledTerm(t, shown, t.sign * s * number))
    return out, sum(r.total for r in out)


def line(expr: str, rolled: List[RolledTerm], total: int, lang: str) -> str:
    """Display the typed expression, the signed terms and the total."""
    parts = []
    for i, r in enumerate(rolled):
        if i == 0:
            parts.append(("-" if r.term.sign < 0 else "") + r.shown)
        else:
            parts.append(("- " if r.term.sign < 0 else "+ ") + r.shown)
    return render("rd_result", lang, expr=expr, terms=" ".join(parts), total=total)
