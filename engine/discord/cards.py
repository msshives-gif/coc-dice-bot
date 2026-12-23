"""The one card every game's result is drawn with: a ``Display`` (engine/table/records.py) as a Discord embed.

The game decides what the card says and for whom (it returns the projection for one viewer); this module only lays
it out and keeps it inside Discord's limits, in one way for every game:

* fitted (engine/text/limits.py::fit, with a mark): the title, the description, each field's name and value, and the
  game's parts of the footer, each to its own limit; then the description again, when the whole card would pass
  Discord's 6,000 characters;
* never dropped: the roll's number in the footer; a field whose name or value would be empty shows a blank instead;
* refused by ``check`` (so the game's tests fail, not the table): a malformed card, a card with no text, and a card
  with more fields than one embed holds (25). A card is one embed: nothing here pages;
* optional: the receipt. One that does not fit is left off; ``with_receipt`` tells a caller that must deliver it.

The content line goes beside the card; engine/discord/roll_posts.py fits it with its warnings to one message.
"""
from __future__ import annotations

import discord

from engine.discord.limits import TooLarge
from engine.table.records import Display, Footer, Section
from engine.text import limits
from engine.text.i18n import localize, render

UNNAMED = "\u200b"          # the name of a field whose section has no heading, or a field left blank
JOIN = " · "                # between the footer's parts


def _pairs(fields) -> bool:
    return isinstance(fields, tuple) and all(isinstance(pair, tuple) and len(pair) == 2 for pair in fields)


def fields_of(display: Display) -> int:
    """How many embed fields the card takes: its fields, and each section's heading and lines and its fields."""
    return len(display.fields) + sum(bool(s.heading or s.lines) + len(s.fields) for s in display.sections)


def check(display) -> None:
    """Refuse a malformed card before anything is drawn: the wrong shapes, text that is not text, no text at all, or
    more fields than one embed holds."""
    footer = getattr(display, "footer", None)
    if (not isinstance(display, Display) or type(display.colour) is not int or not 0 <= display.colour <= 0xffffff
            or not isinstance(display.lines, tuple) or not _pairs(display.fields)
            or not isinstance(display.sections, tuple)
            or any(not isinstance(s, Section) or not isinstance(s.lines, tuple) or not _pairs(s.fields)
                   for s in display.sections)
            or not isinstance(footer, (str, Footer))
            or isinstance(footer, Footer) and footer.number is not None and type(footer.number) is not int
            or type(display.receipt_at) is not int or display.receipt_at < 0):
        raise TypeError("Malformed display")
    parts = (footer.actor, footer.context) if isinstance(footer, Footer) else (footer,)
    text = (display.title, *display.lines, *(v for pair in display.fields for v in pair), *parts,
            *(v for s in display.sections for v in (s.heading, *s.lines, *(w for pair in s.fields for w in pair))))
    extra = (display.receipt, *(() if display.content is None else (display.content,)))
    numbered = isinstance(footer, Footer) and footer.number is not None
    if not all(isinstance(v, str) for v in (*text, *extra)) or not (numbered or any(v.strip() for v in text)):
        raise ValueError("A display needs text")
    if fields_of(display) > limits.FIELDS:
        raise ValueError(f"A display takes {fields_of(display)} fields; one embed holds {limits.FIELDS}")


def footer_text(footer: str | Footer, lang: str) -> str:
    """The footer as shown: the game's parts, joined by " · ", then the roll's number in the shared wording. The
    game's parts are fitted to the room the number leaves, so the number is always there whole."""
    if not isinstance(footer, Footer):
        return limits.fit(localize(footer, lang), limits.FOOTER, separators=())
    number = render("roll_footer", lang, id=footer.number) if footer.number is not None else ""
    room = limits.FOOTER - (len(number) + len(JOIN) if number else 0)
    head = limits.fit(JOIN.join(filter(None, (localize(footer.actor, lang), localize(footer.context, lang)))), room)
    return JOIN.join(filter(None, (head, number)))


def _shown(text: str) -> str:
    return text if text.strip() else UNNAMED


def draw(display: Display, lang: str) -> discord.Embed:
    """The card as an embed: the title, the description's lines, the full-width fields, each section (its heading
    and lines as one field, then its fields side by side), the footer, and the receipt when it fits, within
    Discord's limits as the module says. Raises TooLarge only when the card's fields alone pass 6,000 characters."""
    check(display)

    def text(value) -> str:
        return localize(value, lang)

    embed = discord.Embed(title=limits.fit(text(display.title), limits.TITLE, separators=()), colour=display.colour,
                          description=limits.fit("\n".join(text(line) for line in display.lines), limits.DESCRIPTION))

    def field(name, value, inline) -> None:
        embed.add_field(name=_shown(limits.fit(text(name), limits.FIELD_NAME, separators=())),
                        value=_shown(limits.fit(text(value), limits.FIELD_VALUE)), inline=inline)

    for name, value in display.fields:
        field(name, value, False)
    for section in display.sections:
        if section.heading or section.lines:
            field(section.heading or UNNAMED, "\n".join(text(line) for line in section.lines), False)
        for name, value in section.fields:
            field(name, value, True)
    embed.set_footer(text=footer_text(display.footer, lang))
    excess = len(embed) - limits.EMBED_TOTAL
    if excess > 0:                          # the description gives way, so that no result's field is dropped
        description = embed.description or ""
        embed.description = limits.fit(description, max(0, len(description) - excess))
        if len(embed) > limits.EMBED_TOTAL:
            raise TooLarge(f"embed text {len(embed)} exceeds {limits.EMBED_TOTAL} without its description")
    if display.receipt:
        with_receipt(embed, text(display.receipt), display.receipt_at)
    return embed


def with_receipt(embed: discord.Embed, receipt: str, at: int = 0) -> bool:
    """Put what an action changed on a sheet into the card's description, under its first ``at`` lines (0: first),
    when the card stays within Discord's limits with it. False, the card unchanged, when it does not: a caller that
    must deliver the change then delivers it on its own (engine/discord/announcer.py::Receipt.attach). The ``at``
    lines are counted as the description has them, a leading blank line included; space after the last line is
    dropped, and so is space before the first when the receipt goes first."""
    if not receipt:
        return True
    shown = (embed.description or "").rstrip()
    shown = shown.lstrip() if at <= 0 else shown
    lines = shown.split("\n") if shown else []
    body = "\n".join([*lines[:at], receipt, *lines[at:]])
    if len(body) > limits.DESCRIPTION or len(embed) + len(receipt) + 1 > limits.EMBED_TOTAL:
        return False
    embed.description = body
    return True
