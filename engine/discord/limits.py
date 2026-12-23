"""Discord's limits in one place, and the three ways a screen stays inside them.

* ``fit``: text cut to a limit at a whole line, else at a whole entry of a list, never in the middle of either
  when one is there, with a mark that says something was cut;
* ``pages``: items split into consecutive pages by count and, when asked, by length, so nothing is dropped;
* ``preflight``: a serialized message or form checked against every limit before it is sent.

Never fit an id or a value that names something: page instead.
"""
from __future__ import annotations

from typing import Callable, List, Mapping, Optional, Sequence, Tuple, TypeVar

from engine.storage.generation import BARE_LIMIT

T = TypeVar("T")

# A message
MESSAGE = 2000                      # characters of content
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
CUSTOM_ID = 100                     # as sent; BARE_ID once the generation stamp is taken off
BARE_ID = BARE_LIMIT
LINK = 512

# A form
FORM_TITLE = 45
FORM_FIELDS = 5
FORM_LABEL = 45
FORM_HINT = 100                     # a field's description and its placeholder
TEXT_INPUT = 4000

SEPARATORS = (", ", "、", " · ")    # entries of a list on one line, in either language
MARK = "…"


def fit(text: str, limit: int, *, keep: str = "start", separators: Sequence[str] = SEPARATORS,
        mark: str = MARK) -> str:
    """``text`` within ``limit`` characters, the mark included. ``keep="start"`` keeps the beginning and
    ``keep="end"`` the end.

    1. The cut falls between whole lines, else between whole entries of a list on one line (an entry may end
       exactly at the limit), when that keeps at least half the room.
    2. When a line or an entry would keep less, the cut falls at the last space instead (a whole word).
    3. Otherwise at the limit, stepping back out of a number (with its "#") rather than cutting it in two.
    Prose and single names are no lists: pass ``separators=()``. Never fit an id or a value."""
    if keep not in ("start", "end"):
        raise ValueError("keep is 'start' or 'end'")
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    if keep == "end":                       # the same rule, read from the other end
        return _fit(text[::-1], limit, [s[::-1] for s in separators], mark[::-1], reverse=True)[::-1]
    return _fit(text, limit, separators, mark, reverse=False)


def _fit(text: str, limit: int, separators: Sequence[str], mark: str, *, reverse: bool) -> str:
    room = limit - len(mark)
    if room <= 0:
        return text[:limit]
    return text[:_end(text, room, separators, reverse)] + mark


def _end(text: str, room: int, separators: Sequence[str], reverse: bool) -> int:
    floor = (room + 1) // 2
    line = text.rfind("\n", 0, room + 1)
    if line >= floor:
        return line
    entry = max((text.rfind(s, 0, room + len(s)) for s in separators), default=-1)
    if entry >= floor:
        return entry
    if line > 0 or entry > 0:               # a line or an entry was there, but too short to keep
        space = text.rfind(" ", 0, room + 1)
        if space >= floor:
            return space

    def inside(at: int) -> bool:            # a cut here would split "#123" (read backwards: "321#")
        before, after = text[at - 1], text[at]
        return (before.isdigit() and after.isdigit()) or (
            (before.isdigit() and after == "#") if reverse else (before == "#" and after.isdigit()))
    end = room
    while end > 0 and inside(end):
        end -= 1
    return end if end > 0 else room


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


class TooLarge(ValueError):
    """A message or form Discord would refuse. The text names every limit it passes."""


_SELECTS = (3, 5, 6, 7, 8)          # string, user, role, mentionable and channel menus
RADIO, CHECKBOXES, TEXT_DISPLAY = 21, 22, 10
GROUP_OPTIONS = 10                  # a form's radio or checkbox group: at most 10 options (a radio group 2)
TEXT_DISPLAYS = 4000                # every text display of one message or form together


def preflight(payload: Mapping) -> None:
    """Check a message (``content``, ``embeds``, ``components``) or a form (``title``, ``custom_id``,
    ``components``), serialized as it is sent, against Discord's limits. Raises TooLarge naming each one
    passed. Embed texts are counted without their leading and trailing spaces, as Discord counts them."""
    problems: List[str] = []

    def over(what: str, size: int, most: int) -> None:
        if size > most:
            problems.append(f"{what} {size} exceeds {most}")

    def outside(what: str, value, least: int, most: int) -> None:
        if value is not None and not least <= value <= most:
            problems.append(f"{what} {value} is not between {least} and {most}")

    def length(what: str, text, most: int) -> int:
        size = len(text or "")
        over(what, size, most)
        return size

    def trimmed(what: str, text, most: int, *, needed: bool = False) -> int:
        size = len((text or "").strip())
        if needed and not size:
            problems.append(f"{what} is empty")
        over(what, size, most)
        return size

    form = "title" in payload and "custom_id" in payload
    parts = list(payload.get("components") or ())
    ids: List[str] = []
    shown = [0]                             # the text displays' characters together
    if form:
        length("form title", payload["title"], FORM_TITLE)
        length("form id", payload["custom_id"], CUSTOM_ID)
        if not payload["custom_id"]:
            problems.append("the form's custom id is empty")
        outside("form fields", len(parts), 1, FORM_FIELDS)
    else:
        length("content", payload.get("content"), MESSAGE)
        embeds = list(payload.get("embeds") or ())
        over("embeds", len(embeds), EMBEDS)
        total = 0
        for embed in embeds:
            total += trimmed("embed title", embed.get("title"), TITLE)
            total += trimmed("embed description", embed.get("description"), DESCRIPTION)
            total += trimmed("embed footer", (embed.get("footer") or {}).get("text"), FOOTER)
            total += trimmed("embed author", (embed.get("author") or {}).get("name"), TITLE)
            fields = embed.get("fields") or ()
            over("embed fields", len(fields), FIELDS)
            for field in fields:
                total += trimmed("field name", field.get("name"), FIELD_NAME, needed=True)
                total += trimmed("field value", field.get("value"), FIELD_VALUE, needed=True)
        over("embed text", total, EMBED_TOTAL)
        over("rows", len([p for p in parts if p.get("type") == 1]), ROWS)
        for row in parts:
            inner = row.get("components") or ()
            if row.get("type") == 1:
                over("row width", sum(ROW_WIDTH if part.get("type") in _SELECTS else 1 for part in inner), ROW_WIDTH)

    def choices(what: str, part: Mapping, least: int, most: int) -> None:
        options = part.get("options") or ()
        outside(f"{what} options", len(options), least, most)
        for option in options:
            for key in ("label", "value", "description"):
                length(f"option {key}", option.get(key), OPTION_TEXT)
        low, high = part.get("min_values"), part.get("max_values")
        if part.get("type") != RADIO:
            outside(f"{what} min_values", low, 0, most)
            outside(f"{what} max_values", high, 1, most)
        # Left out, a menu's max_values is 1 and a checkbox group's is its number of options.
        most_chosen = high if high is not None else (len(options) if part.get("type") == CHECKBOXES else 1)
        if options and (low or 0) > most_chosen:
            problems.append(f"{what} min_values {low} above max_values {most_chosen}")
        if options and most_chosen > len(options) and part.get("type") in (3, CHECKBOXES):
            problems.append(f"{what} max_values {most_chosen} above its {len(options)} options")

    def check(part: Mapping) -> None:
        kind = part.get("type")
        if "custom_id" in part:
            length("custom id", part["custom_id"], CUSTOM_ID)
            ids.append(part["custom_id"])
        if kind == 2:
            length("button label", part.get("label"), BUTTON_LABEL)
            length("link", part.get("url"), LINK)
            if not part.get("label") and not part.get("emoji") and not part.get("sku_id"):
                problems.append("a button has neither label nor emoji")
        elif kind in _SELECTS:
            length("placeholder", part.get("placeholder"), PLACEHOLDER)
            if kind == 3:
                choices("menu", part, 1, OPTIONS)
            else:
                outside("menu min_values", part.get("min_values"), 0, OPTIONS)
                outside("menu max_values", part.get("max_values"), 1, OPTIONS)
        elif kind == RADIO:
            choices("radio group", part, 2, GROUP_OPTIONS)
        elif kind == CHECKBOXES:
            choices("checkbox group", part, 1, GROUP_OPTIONS)
        elif kind == TEXT_DISPLAY:
            shown[0] += len(part.get("content") or "")
        elif kind == 4:
            length("form label", part.get("label"), FORM_LABEL)
            length("text placeholder", part.get("placeholder"), FORM_HINT)
            length("text default", part.get("value"), TEXT_INPUT)
            low, high = part.get("min_length"), part.get("max_length")
            outside("text min_length", low, 0, TEXT_INPUT)
            outside("text max_length", high, 1, TEXT_INPUT)
            if low is not None and high is not None and low > high:
                problems.append(f"text min_length {low} above max_length {high}")
        elif kind == 18:                    # a form field's label and hint, around its input
            length("form label", part.get("label"), FORM_LABEL)
            length("form hint", part.get("description"), FORM_HINT)
        if isinstance(part.get("component"), Mapping):
            check(part["component"])
        for child in part.get("components") or ():
            check(child)

    for part in parts:
        check(part)
    over("text displays", shown[0], TEXT_DISPLAYS)
    if any(not key for key in ids) or len(set(ids)) != len(ids):
        problems.append("an empty or repeated custom id")
    if problems:
        raise TooLarge("; ".join(problems))
