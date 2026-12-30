"""Discord's sizes in one place, and the one rule for making text and lists fit them. No Discord objects: the rules
side (a game's text) uses this as well as the Discord side. ``engine/discord/limits.py::preflight`` checks a whole
serialized message against the same numbers.

* ``fit``: text cut to a limit at a whole line, else at a whole entry of a list, else at a word, never in the middle
  of a number or of a Discord token (a timestamp, a mention, a custom emoji), with a mark that says something was cut;
* ``distinct``: several labels fitted so that two different texts never read the same;
* ``pages`` and ``page_of``: items split into consecutive pages by count and, when asked, by length, so nothing is
  dropped.

Never fit an id or a value that names something: page instead.
"""
from __future__ import annotations

import re
from typing import Callable, List, Optional, Sequence, Tuple, TypeVar

T = TypeVar("T")

# A message
MESSAGE = 2000                      # characters of content
NARROW = 34                         # target columns for a compact monospace view
REPORT_TEXT = 1000
MENTION_USERS = 100
EMBEDS = 10
TITLE = 256                         # an embed's title, a field's name, the author's name
DESCRIPTION = 4096
FIELDS = 25
FIELD_NAME = 256
FIELD_VALUE = 1024
FOOTER = 2048
EMBED_TOTAL = 6000                  # every embed of one message together

# Its controls
ROWS = 5
ROW_WIDTH = 5                       # five buttons, or one menu, a row
CONTROLS = ROWS * ROW_WIDTH         # 25 on one message
OPTIONS = 25                        # in one menu
BUTTON_LABEL = 80
OPTION_TEXT = 100                   # an option's label, value and description
PLACEHOLDER = 150
CUSTOM_ID = 100                     # as sent, the generation stamp included (engine/storage/generation.py)
LINK = 512

# A form
FORM_TITLE = 45
FORM_FIELDS = 5
FORM_LABEL = 45
FORM_HINT = 100                     # a field's description and its placeholder
TEXT_INPUT = 4000
GROUP_OPTIONS = 10                  # a form's radio or checkbox group: at most 10 options (a radio group 2)
TEXT_DISPLAYS = 4000                # every text display of one message or form together

SEPARATORS = (", ", "、", " · ")    # entries of a list on one line, in either language
MARK = "…"

# What Discord draws from one piece of markup: a timestamp, a user, role or channel mention, a custom emoji.
_TOKEN = re.compile(r"<(?:t:-?\d+(?::[a-zA-Z])?|[@#][!&]?\d+|a?:\w+:\d+)>")


def timestamp_boundary(text: str, limit: int) -> int:
    """Where to cut ``text`` at ``limit`` without splitting a timestamp, mention or custom emoji: the token's opening
    bracket when one runs across ``limit``, else ``limit``."""
    start = text.rfind("<", 0, limit)
    if start >= 0:
        token = _TOKEN.match(text, start)
        if token and token.end() > limit:
            return start
    return limit


def fit(text: str, limit: int, *, keep: str = "start", separators: Sequence[str] = SEPARATORS,
        mark: str = MARK, lines_only: bool = False) -> str:
    """``text`` within ``limit`` characters, the mark included. ``keep="start"`` keeps the beginning and
    ``keep="end"`` the end. ``room`` is the limit less the mark; ``half`` is half the room.

    1. Text within the limit is returned as it is.
    2. When the room is gone (the limit no longer than the mark), as much of the mark as fits.
    3. The cut falls between whole lines, when that keeps at least ``half``. With ``lines_only`` (a text whose lines
       must stay whole, such as one dated event a line) the last whole line is kept however short, else nothing.
    4. Else between whole entries of a list on one line (an entry may end exactly at the limit), when that keeps
       at least ``half``.
    5. Else at the last space (a whole word), when that keeps at least ``half``.
    6. Else at the limit, stepping back out of a run of digits (with its "#"), down to keeping nothing.
    No cut, at any step, falls inside a Discord token (``<t:…>``, a mention, a custom emoji): it steps back to the
    token's start, down to keeping nothing. Prose and single names are no lists: pass ``separators=()``. Never fit
    an id or a value."""
    if keep not in ("start", "end"):
        raise ValueError("keep is 'start' or 'end'")
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    spans = [(t.start(), t.end()) for t in _TOKEN.finditer(text)]
    if keep == "end":                       # the same rule, read from the other end
        size = len(text)
        spans = [(size - e, size - b) for b, e in reversed(spans)]
        return _fit(text[::-1], limit, [s[::-1] for s in separators], mark[::-1], spans, lines_only,
                    reverse=True)[::-1]
    return _fit(text, limit, separators, mark, spans, lines_only, reverse=False)


def _fit(text: str, limit: int, separators: Sequence[str], mark: str, spans, lines_only: bool, *,
         reverse: bool) -> str:
    room = limit - len(mark)
    if room <= 0:
        return mark[:limit]
    return text[:_end(text, room, separators, spans, lines_only, reverse)] + mark


def _end(text: str, room: int, separators: Sequence[str], spans, lines_only: bool, reverse: bool) -> int:
    def splits(at: int) -> bool:            # a cut here would split a token
        return any(b < at < e for b, e in spans)

    half = (room + 1) // 2
    line = text.rfind("\n", 0, room + 1)
    if lines_only:
        return max(line, 0)
    if line >= half:
        return line
    for at in sorted({at for s in separators for at in _all(text, s, room + len(s))}, reverse=True):
        if at < half:
            break
        if not splits(at):
            return at
    space = text.rfind(" ", 0, room + 1)
    if space >= half:
        return space

    def inside(at: int) -> bool:            # a cut here would split "#123" (read backwards: "321#")
        before, after = text[at - 1], text[at]
        return (before.isdigit() and after.isdigit()) or (
            (before.isdigit() and after == "#") if reverse else (before == "#" and after.isdigit()))
    end = room
    while end > 0 and inside(end):
        end -= 1
    while end > 0 and splits(end):
        end = next(b for b, e in spans if b < end < e)
    return end


def _all(text: str, separator: str, upto: int) -> List[int]:
    """Every place ``separator`` starts and ends before ``upto``."""
    out, at = [], text.find(separator) if separator else -1
    while 0 <= at and at + len(separator) <= upto:
        out.append(at)
        at = text.find(separator, at + 1)
    return out


def distinct(texts: Sequence[str], limit: int, **how) -> List[str]:
    """Each text fitted within ``limit`` so that two different texts never read the same anywhere in the result
    (equal texts keep equal labels). Going in order, a label that reads like another text's keeps its end
    instead, else it is numbered " (1)", " (2)"..., or "1", "2"... where the limit leaves no room for the
    brackets. Only where the limit leaves no room for even one digit may a clash remain; nothing ever exceeds
    ``limit``."""
    how = dict(how)
    keep = how.pop("keep", "start")
    out = [fit(t, limit, keep=keep, **how) for t in texts]

    def taken(label: str, n: int) -> bool:
        return any(out[m] == label and texts[m] != texts[n] for m in range(len(out)) if m != n)

    for n, text in enumerate(texts):
        if not taken(out[n], n):
            continue
        other = fit(text, limit, keep="end" if keep == "start" else "start", **how)
        if not taken(other, n):
            out[n] = other
            continue
        for k in range(1, len(texts) + 2):
            found = next((label for tag in (f" ({k})", str(k)) if limit - len(tag) >= 1
                          and not taken(label := fit(text, limit - len(tag), keep=keep, **how) + tag, n)), None)
            if found:
                out[n] = found
                break
    return out


def apart(texts: Sequence[str], rooms: Sequence[int], **how) -> List[str]:
    """Names shown side by side, each with its own room (a column whose rows leave different space): each is
    fitted to its room, and those that would then read like another, different one are fitted together with
    ``distinct`` to the smallest room among them, so that two different names never read the same."""
    out = [fit(text, room, **how) for text, room in zip(texts, rooms)]
    clash = [n for n in range(len(out)) if any(out[m] == out[n] and texts[m] != texts[n] for m in range(len(out)))]
    if clash:
        for n, shown in zip(clash, distinct([texts[n] for n in clash], min(rooms[n] for n in clash), **how)):
            out[n] = shown
    return out


def pages(items: Sequence[T], size: int, *, measure: Optional[Callable[[T], int]] = None,
          limit: Optional[int] = None) -> List[Tuple[T, ...]]:
    """Every item, in order, on consecutive pages of at most ``size`` items and, with ``measure``, of at most
    ``limit`` in total. An item larger than ``limit`` alone gets a page of its own. There is always one page,
    empty when there are no items."""
    if size < 1 or (measure is None) != (limit is None):
        raise ValueError("pages needs a size, and a measure only with a limit")
    out: List[Tuple[T, ...]] = []
    page: List[T] = []
    used = 0
    for item in items:
        weight = measure(item) if measure else 0
        if page and (len(page) == size or (measure and used + weight > limit)):
            out.append(tuple(page))
            page, used = [], 0
        page.append(item)
        used += weight
    out.append(tuple(page))
    return out


def page_of(windows: Sequence[Sequence[T]], item: T) -> int:
    """The page of ``windows`` (from ``pages``) holding ``item``; 0 when none does."""
    return next((n for n, window in enumerate(windows) if item in window), 0)
