"""The skills panel of the creation screens: one list of skills, as on a paper sheet.

Every occupation skill and every skill holding points is listed in alphabetical order with its
present value and where the points came from; with ``full`` the untouched skills are listed too, at
the value the sheet holds for them (their base, or a value a talent gave). Presentation only: the
rows come from the creation check (cocbot.occupations.rules), the bases from
cocbot.characters.skill_bases.skill_bases and the stored values from the investigator.

Review omits column padding. Other English tables use a fixed name column.
Other languages use a plain list, because CJK text is double-width in a code block.
"""
from __future__ import annotations

import unicodedata
from typing import Collection, Iterable, List, Mapping, Optional, Sequence, Tuple

from cocbot.occupations.rules import SkillRow
from cocbot.specializations import family_of, short_name

from engine.text.limits import apart, distinct

NAME_WIDTH = 18
# (on the current form, occupation skill, neither)
MARKS_TABLE = ("»", "•", " ")          # inside the English code block: one column each in any font
MARKS_LIST = ("▶", "■", "▫")           # in a list, where the three must look different at a glance
CREDIT_KEY = "credit_rating"


def marks(lang: str) -> Tuple[str, str, str]:
    return MARKS_TABLE if lang == "en" else MARKS_LIST


def has_points(row: SkillRow) -> bool:
    return bool(row.occupation_points or row.interest_points or row.archetype_points or row.package_points)


def panel_rows(check_rows: Sequence[SkillRow], bases: Mapping[str, Optional[int]], offered: Iterable[str],
               names: Mapping[str, str], full: bool = False,
               current: Optional[Mapping[str, int]] = None) -> Tuple[List[SkillRow], List[str]]:
    """The rows to list, in alphabetical order of the shown name, and the keys among them whose value
    is not known. Always: occupation skills and skills with points. With ``full``: every other skill
    offered under the ruleset too, at the value stored for it (``current``, e.g. one a talent gave)
    or else its base; a derived base that cannot be worked out yet is listed as unknown."""
    rows = [r for r in check_rows if r.is_occupation_skill or has_points(r)]
    unknown: List[str] = [r.key for r in rows if r.key in bases and bases[r.key] is None]
    if full:
        have = {r.key for r in rows}
        for k in offered:
            if k in have:
                continue
            value = (current or {}).get(k, bases.get(k))
            if value is None:
                unknown.append(k)
            rows.append(SkillRow(k, int(value or 0), 0, 0, False))
    return sorted(rows, key=lambda r: (names.get(r.key, r.key).casefold(), r.key)), unknown


def fit_names(named: Sequence[Tuple[str, str]], width: int = NAME_WIDTH) -> List[str]:
    """The English table's name column, one per (key, name): a specialization too long for it first gets its
    family's short name ("Lang (Mandarin)", "Surv (Arctic)"); anything still too long is cut with an ellipsis, over
    the whole column, so that two different names never read the same (limits.distinct)."""
    shown = []
    for key, name in named:
        family = family_of(key)
        if len(name) > width and family and "(" in name:
            name = f"{short_name(family)} {name[name.index('('):]}"
        shown.append(name)
    return distinct(shown, width, separators=())


def _mark(row: SkillRow, form_keys: Sequence[str], lang: str) -> str:
    form, occ, none = marks(lang)
    if row.key in form_keys:
        return form
    return occ if row.is_occupation_skill else none


REVIEW_WIDTH = 30


def _width(text):
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in text)


def _compact(name, value, base, sources, lang, credit):
    """Keep every amount and its source. Spend the last columns on the name."""
    room = REVIEW_WIDTH - 2  # the mark and space
    parts = [(n, zh if lang == "zh" else letter) for n, letter, _, zh in sources if n]
    suffix = " " + value
    if parts:
        suffix += "=" + base + "".join(f"+{n}{tag}" for n, tag in parts)
    if credit:
        span = f" ({credit[0]}-{credit[1]})"
        if _width(name + suffix + span) <= room:
            suffix += span
    if parts and _width(name + suffix) > room:
        suffix = f" {value}={base}+" + "".join(f"{n}{tag[0]}" for n, tag in parts)
    # apart() works in code points and may keep either end to resolve collisions.
    left = room - _width(suffix)
    size = len(name) if _width(name) <= left else left // max(map(_width, name), default=1)
    return suffix, max(1, size)


def panel_lines(rows: Sequence[SkillRow], names: Mapping[str, str], lang: str = "en", pulp: bool = False,
                form_keys: Sequence[str] = (), credit: Optional[Tuple[int, int]] = None,
                unknown: Collection[str] = (), *, compact=False) -> List[str]:
    """One line per skill. ``form_keys`` are the occupation skills the point forms open now;
    ``credit`` is the occupation's Credit Rating range, shown with that row's name."""
    out: List[str] = []
    labels, suffixes, rooms = [], [], []
    column = fit_names([(r.key, f"Credit ({credit[0]}-{credit[1]})" if credit and r.key == CREDIT_KEY  # type: ignore[index]
                         else names.get(r.key, r.key)) for r in rows]) if lang == "en" else ()
    for n, r in enumerate(rows):
        name = names.get(r.key, r.key)
        is_credit = bool(credit) and r.key == CREDIT_KEY
        lost = r.key in unknown                             # no base, so no value either
        value, base = ("?", "?") if lost else (str(r.total), str(r.base))
        sources = ((r.archetype_points if pulp else 0, "a", "Arc", "原"),
                   (r.occupation_points, "o", "Occ", "职"), (r.interest_points, "i", "Int", "兴"),
                   (r.package_points, "p", "Pkg", "经历"))          # experience package points
        if compact:
            suffix, room = _compact(name, value, base, sources, lang, credit if is_credit else None)
            rooms.append(room)
            labels.append(name.replace("`", "ʼ"))
            suffixes.append(suffix)
        elif lang == "en":
            shown = column[n]                               # Credit's range is in the name column, so the row stays narrow
            parts = ""
            if has_points(r):
                parts = f"  {base}" + "".join(f"+{points}{letter}" for points, letter, _, _ in sources if points)
            out.append(f"{_mark(r, form_keys, lang)} {shown:<{NAME_WIDTH}}{value:>4}{parts}".rstrip())
        else:
            parts = ""
            if has_points(r):
                parts = f" = {base}" + "".join(f" + {(zh if lang == 'zh' else en)}{points}"
                                                 for points, _, en, zh in sources if points)
            rng = f" ({credit[0]}-{credit[1]})" if is_credit else ""  # type: ignore[index]
            out.append(f"{_mark(r, form_keys, lang)} **{name}** {value}{parts}{rng}")
    if compact:
        fitted = apart(labels, rooms, separators=())
        return [f"{_mark(row, form_keys, lang)} {name}{suffix}"
                for row, name, suffix in zip(rows, fitted, suffixes)]
    return out


HEADER = f"  {'SKILL':<{NAME_WIDTH}}{'NOW':>4}"


def pack(lines: Sequence[str], lang: str, limits: Sequence[int], total: Optional[int] = None,
         more: str = "… {n} more", *, compact=False) -> List[str]:
    """Lines packed, in order, into text blocks no longer than ``limits`` (one block per limit) and
    no longer than ``total`` together. English blocks are code blocks and the first carries the column
    header. Lines that do not fit are never dropped silently: ``more`` (with their number) ends the
    last block, and when not even one line fits it is the whole result. Empty input gives a dash."""
    if not lines:
        return ["—"]
    table = lang == "en"
    wrap = 8 if table else 0                         # the code fence around a block
    note_room = len(more.format(n=len(lines))) + 1
    left_total = total if total is not None else sum(limits)
    blocks: List[List[str]] = []
    rows_left = list(lines)
    for limit in limits:
        room = min(limit, left_total) - wrap - note_room
        block: List[str] = []
        if table and not compact and not blocks:
            room -= len(HEADER) + 1
        while rows_left and len(rows_left[0]) + 1 <= room:
            room -= len(rows_left[0]) + 1
            block.append(rows_left.pop(0))
        if not block:
            break
        if table and not compact and not blocks:
            block.insert(0, HEADER)
        blocks.append(block)
        left_total -= sum(len(x) + 1 for x in block) + wrap
        if not rows_left:
            break
    if not blocks:
        return [more.format(n=len(rows_left))]
    if rows_left:
        blocks[-1].append(more.format(n=len(rows_left)))
    return [("```\n" + "\n".join(b) + "\n```") if table else "\n".join(b) for b in blocks]
