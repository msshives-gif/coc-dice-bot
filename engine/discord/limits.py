"""A message or form checked against Discord's limits before it is sent (``preflight``).

The numbers themselves, and the rule for making text and lists fit them, are Discord-free and live in
engine/text/limits.py, where a game's rules side can use them too.
"""
from __future__ import annotations

from typing import List, Mapping

from engine.text import limits as size


class TooLarge(ValueError):
    """A message or form Discord would refuse. The text names every limit it passes."""


_SELECTS = (3, 5, 6, 7, 8)          # string, user, role, mentionable and channel menus
RADIO, CHECKBOXES, TEXT_DISPLAY = 21, 22, 10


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
        length("form title", payload["title"], size.FORM_TITLE)
        length("form id", payload["custom_id"], size.CUSTOM_ID)
        if not payload["custom_id"]:
            problems.append("the form's custom id is empty")
        outside("form fields", len(parts), 1, size.FORM_FIELDS)
    else:
        length("content", payload.get("content"), size.MESSAGE)
        embeds = list(payload.get("embeds") or ())
        over("embeds", len(embeds), size.EMBEDS)
        total = 0
        for embed in embeds:
            total += trimmed("embed title", embed.get("title"), size.TITLE)
            total += trimmed("embed description", embed.get("description"), size.DESCRIPTION)
            total += trimmed("embed footer", (embed.get("footer") or {}).get("text"), size.FOOTER)
            total += trimmed("embed author", (embed.get("author") or {}).get("name"), size.TITLE)
            fields = embed.get("fields") or ()
            over("embed fields", len(fields), size.FIELDS)
            for field in fields:
                total += trimmed("field name", field.get("name"), size.FIELD_NAME, needed=True)
                total += trimmed("field value", field.get("value"), size.FIELD_VALUE, needed=True)
        over("embed text", total, size.EMBED_TOTAL)
        over("rows", len([p for p in parts if p.get("type") == 1]), size.ROWS)
        for row in parts:
            inner = row.get("components") or ()
            if row.get("type") == 1:
                over("row width", sum(size.ROW_WIDTH if part.get("type") in _SELECTS else 1 for part in inner), size.ROW_WIDTH)

    def choices(what: str, part: Mapping, least: int, most: int) -> None:
        options = part.get("options") or ()
        outside(f"{what} options", len(options), least, most)
        for option in options:
            for key in ("label", "value", "description"):
                length(f"option {key}", option.get(key), size.OPTION_TEXT)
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
            length("custom id", part["custom_id"], size.CUSTOM_ID)
            ids.append(part["custom_id"])
        if kind == 2:
            length("button label", part.get("label"), size.BUTTON_LABEL)
            length("link", part.get("url"), size.LINK)
            if not part.get("label") and not part.get("emoji") and not part.get("sku_id"):
                problems.append("a button has neither label nor emoji")
        elif kind in _SELECTS:
            length("placeholder", part.get("placeholder"), size.PLACEHOLDER)
            if kind == 3:
                choices("menu", part, 1, size.OPTIONS)
            else:
                outside("menu min_values", part.get("min_values"), 0, size.OPTIONS)
                outside("menu max_values", part.get("max_values"), 1, size.OPTIONS)
        elif kind == RADIO:
            choices("radio group", part, 2, size.GROUP_OPTIONS)
        elif kind == CHECKBOXES:
            choices("checkbox group", part, 1, size.GROUP_OPTIONS)
        elif kind == TEXT_DISPLAY:
            shown[0] += len(part.get("content") or "")
        elif kind == 4:
            length("form label", part.get("label"), size.FORM_LABEL)
            length("text placeholder", part.get("placeholder"), size.FORM_HINT)
            length("text default", part.get("value"), size.TEXT_INPUT)
            low, high = part.get("min_length"), part.get("max_length")
            outside("text min_length", low, 0, size.TEXT_INPUT)
            outside("text max_length", high, 1, size.TEXT_INPUT)
            if low is not None and high is not None and low > high:
                problems.append(f"text min_length {low} above max_length {high}")
        elif kind == 18:                    # a form field's label and hint, around its input
            length("form label", part.get("label"), size.FORM_LABEL)
            length("form hint", part.get("description"), size.FORM_HINT)
        if isinstance(part.get("component"), Mapping):
            check(part["component"])
        for child in part.get("components") or ():
            check(child)

    for part in parts:
        check(part)
    over("text displays", shown[0], size.TEXT_DISPLAYS)
    if any(not key for key in ids) or len(set(ids)) != len(ids):
        problems.append("an empty or repeated custom id")
    if problems:
        raise TooLarge("; ".join(problems))
