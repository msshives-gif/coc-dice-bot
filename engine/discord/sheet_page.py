"""One sheet page as a game returns it: checked before anything is drawn, and drawn as a card when it has a tone or
an image (engine/table/contracts.py::Page). The screens around it are engine/discord/sheets.py."""
from __future__ import annotations

import re
from dataclasses import replace
from ipaddress import ip_address
from urllib.parse import urlsplit

import discord

from engine.table import contracts
from engine.text import limits
from engine.text.i18n import localize

# The colour of each tone (contracts.TONES); any other page draws in the plain one.
COLOURS = {"draft": discord.Color.light_grey(), "ready": discord.Color.dark_teal(),
           "archived": discord.Color.dark_grey()}
PLAIN = discord.Color.blurple()
EMPTY = "—"  # a field is never empty
CONTROLS = limits.CONTROLS - 5   # tabs and sections together, with a row left for the page's own buttons


def _portrait(url):
    if not url or len(url) > limits.LINK or any(c.isspace() or ord(c) < 32 for c in url):
        return False
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme not in ("http", "https") or not host or parsed.port == 0 or parsed.netloc.endswith(":"):
            return False
        if ":" in host or re.fullmatch(r"[0-9.]+", host):
            return bool(ip_address(host))
        host = host.encode("idna").decode("ascii")
        return "." in host and len(host) <= 253 and all(
            re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", part) for part in host.split("."))
    except ValueError:  # malformed address, host or port
        return False


def _text(items) -> bool:
    return all(isinstance(item, str) for item in items)


def checked(page):
    """The page and its texts, or TypeError naming what is malformed."""
    if (not isinstance(page, contracts.Page)
            or not all(isinstance(group, tuple) for group in (page.fields, page.lines, page.pages, page.sections,
                                                              page.tabs, page.more))
            or not all(isinstance(pair, tuple) and len(pair) == 2 for pair in page.fields)
            or not all(isinstance(s, contracts.Section) and isinstance(s.rows, tuple) for s in page.sections)
            or len({s.key for s in page.sections}) != len(page.sections) or len(page.sections) > 10):
        raise TypeError("Malformed sheet_view page")
    rows = [row for section in page.sections for row in section.rows]
    for row in rows:
        if choice := row.choice:
            if (not isinstance(choice, contracts.RowChoice) or not _text((choice.label, choice.preview))
                    or not isinstance(choice.options, tuple) or not 2 <= len(choice.options) < limits.CONTROLS
                    or not all(len(pair) == 2 and _text(pair) for pair in choice.options)):
                raise TypeError("Invalid row alternatives")
    content = (page.title, *page.lines, page.footer, *(v for pair in page.fields for v in pair))
    pairs = [pair for s in page.sections for pair in (*s.edits, *s.buttons)]
    texts = (*content, *page.pages,
             *(t for s in page.sections for t in (s.key, s.title, s.empty, s.add, s.remove, s.pick, s.pick_label,
                                                  s.full, s.heading, s.intro, s.footer, s.blocked, s.host, s.token)),
             *(t for row in rows for t in (row.label, row.line, row.brief, *row.detail, *row.compact)),
             *(t for row in rows for pair in row.actions for t in pair), *(t for pair in pairs for t in pair))
    if (not _text(texts)
            or not all(isinstance(s.edits, tuple) and isinstance(s.buttons, tuple) for s in page.sections)
            or not all(isinstance(pair, tuple) and len(pair) == 2 for pair in pairs)
            or not all(isinstance(s.form, (str, type(None))) for s in page.sections)
            or not all(isinstance(row, contracts.Row) and type(row.id) is int and 0 < row.id < 2**63
                       and isinstance(row.detail, tuple) and isinstance(row.compact, tuple) and isinstance(row.actions, tuple)
                       and all(len(pair) == 2 for pair in row.actions)
                       for row in rows)):
        raise TypeError("sheet_view must return a Page of text")
    for section in page.sections:
        if (not _text((section.stale_change,)) or section.layouts is not None and
                (section.heading or len(section.layouts) != 2 or not _text(section.layouts))):
            raise TypeError("Invalid section layouts or change notice")
        if (section.pick and section.host or section.token and type(section.revision) is not int
                or len({row.id for row in section.rows}) != len(section.rows)
                or any(not _text((key, title)) or type(selected) is not bool for key, title, selected in section.links)):
            raise TypeError("Invalid section destination, revision or row identity")
    # Tabs name the pages, every one once, in order, with room left on the message for the page's other buttons;
    # a card takes one of the tones.
    if (not all(isinstance(tab, contracts.Tab) and _text((tab.key, tab.label, tab.emoji)) for tab in page.tabs)
            or page.tabs and (tuple(tab.key for tab in page.tabs) != page.pages
                              or len(set(page.pages)) != len(page.pages))
            or len(page.tabs) + len(page.sections) > CONTROLS
            or not _text((page.tone, page.image, *page.more)) or page.more and len(page.more) != 2
            or page.tone and page.tone not in contracts.TONES):
        raise TypeError("sheet_view must name every page once by tab, in order, and a known tone")
    # A greyed button names one the row or section offers: a misspelt kind would grey nothing.
    offered = [(s.greyed, {target for target, _ in s.buttons}) for s in page.sections]
    for section in page.sections:
        links = {key for key, _, needs_row in section.links if needs_row}
        offered.extend((row.greyed, {kind for kind, _ in row.actions} | {"remove"} | links)
                       for row in section.rows)
    if not all(isinstance(greyed, tuple) and all(isinstance(k, str) and k in kinds for k in greyed)
               for greyed, kinds in offered):
        raise TypeError("sheet_view greys a button it does not offer")
    return page, content


def localized(page, lang):
    """The page's title, footer, fields and note in ``lang``."""
    return replace(page, title=localize(page.title, lang), footer=localize(page.footer, lang),
                   fields=tuple((localize(name, lang), localize(value, lang)) for name, value in page.fields),
                   more=tuple(localize(text, lang) for text in page.more))


def is_card(page) -> bool:
    return bool(page.tone or page.image)


def _room(embed, name, value) -> bool:
    return len(embed.fields) < limits.FIELDS and len(embed) + len(name) + len(value) <= limits.EMBED_TOTAL


def _fitted(text, limit):
    """Text within ``limit``, and whether anything was left out."""
    shown = limits.fit(text, limit, separators=())
    return shown, shown != text


def layout(page):
    """Reserve the same space for pagination and rendering, including a possible overflow note."""
    title, cut_title = _fitted(page.title, limits.TITLE)
    footer, cut_footer = _fitted(page.footer, limits.FOOTER)
    note = ()
    if page.more:
        note = tuple(_fitted(text if text.strip() else EMPTY, limit)[0]
                     for text, limit in zip(page.more, (limits.FIELD_NAME, limits.FIELD_VALUE)))
    omitted = cut_title or cut_footer
    room = min(limits.DESCRIPTION, limits.EMBED_TOTAL - len(title) - len(footer) - sum(map(len, note)))
    return title, footer, note, omitted, max(room, 0)


def card(page, lines, *, public=False) -> discord.Embed:
    """The page as a card, with ``lines`` as its text. What does not fit (the title, footer or text past Discord's
    sizes, or together past the card's total; a field too long; fields past the card's room) is left out, and then
    the page's ``more`` note takes the last place, its room kept from the start."""
    title, footer, note, omitted, room = layout(page)
    embed = discord.Embed(title=title or None, description="\n".join(lines), color=COLOURS.get(page.tone, PLAIN))
    embed.set_footer(text=footer)
    if len(embed.description) > room:
        embed.description = limits.fit(embed.description, room, mark="")   # the note says the rest
        omitted = True
    for name, value in page.fields:
        name, value = (name if name.strip() else EMPTY), (value if value.strip() else EMPTY)   # never blank
        if len(name) > limits.FIELD_NAME or len(value) > limits.FIELD_VALUE:
            name = limits.fit(name, limits.FIELD_NAME, separators=())
            value = limits.fit(value, limits.FIELD_VALUE, mark="")
            if not value.strip():
                value = EMPTY
            omitted = True
        if not _room(embed, name, value):
            omitted = True
            break
        embed.add_field(name=name, value=value, inline=False)
    if omitted and note:
        while embed.fields and not _room(embed, *note):
            embed.remove_field(len(embed.fields) - 1)
        embed.add_field(name=note[0], value=note[1], inline=False)
    # A link is never cut, and one that is not a usable web address is left out rather than refuse the card.
    if _portrait(page.image):
        embed.set_thumbnail(url=page.image)
    if public:
        embed.timestamp = discord.utils.utcnow()   # a posted sheet says when it was read
    return embed
