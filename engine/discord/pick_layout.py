"""Filter and partition a list once, keeping tick summaries outside the row budget."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from engine.discord import tick_menu
from engine.text import limits
from engine.text.i18n import localize, render
from engine.text.post_text import escape_markdown


@dataclass(frozen=True)
class Layout:
    """How `picker.listing` draws its own controls, for a host whose screen already has a layout of its own.
    The defaults are the shared picker's. Captions are text in the screen's language.

    `rows` names a row for any of the controls it draws: "entry", "category", "search", "clear", "previous",
    "next", "clear_ticks" (others flow as Discord places them). `category` captions the category menu, `every`
    False leaves out its "every category" choice, and `turns` captions the two choices that turn its page when
    there are more categories than one menu holds (a turn opens the first category of that page). `arrows`
    captions Previous and Next, and `position(page, count)` gives the title as drawn on a page (1-based), saying
    the page in it: the heading and the menu caption then carry the page, and no page line is drawn. `search`
    is Search's (caption, emoji). With `filtered` the host chose the entries itself (its own search or category):
    the listing neither filters them nor says what it found, and the category menu only marks the chosen one.
    `clear` False never draws Clear search."""
    rows: dict = field(default_factory=dict)
    category: str = ""
    every: bool = True
    turns: tuple = ()
    arrows: tuple = ()
    position: Callable | None = None
    search: tuple = ()
    filtered: bool = False
    clear: bool = True


def _folded(text, split):
    """Words as a search compares them: in any case, and split at the list's own separators (Picks.split)."""
    for mark in split:
        text = text.replace(mark, " ")
    return text.casefold()


def _matches(entry, words, names, split=""):
    text = _folded(" ".join((entry.label, entry.line, entry.words, names.get(entry.category, ""))), split)
    terms = _folded(words, split).split()
    return all(word in text for word in terms) if terms else not words.strip()


def _shown(entries, spot, names, split):
    """The one filter: the chosen category, then every word of the search."""
    return [e for e in entries if (not spot.category or e.category == spot.category)
            and _matches(e, spot.words, names, split)]


def _marked(entry):
    return f"{entry.mark} {entry.label}" if entry.mark else entry.label


def _listed(entry):
    return " · ".join(part for part in (_marked(entry), entry.disabled, entry.line) if part)


def _said(picks, spot, entries, names, lang, notes=()):
    """What the listing says about its own filter: the category, what a search found, or an empty list. The
    reason for hidden entries is said once, also when the host's own `notes` already say it."""
    lines = []
    if spot.category:
        lines.append(render("browse_category", lang, name=escape_markdown(names[spot.category])))
    if spot.words:
        words, within = escape_markdown(spot.words), escape_markdown(names.get(spot.category, ""))
        if entries:
            lines.append(render("browse_found_in", lang, count=len(entries), words=words, name=within) if within
                         else render("browse_found", lang, count=len(entries), words=words))
        else:
            lines.append(render("browse_none_in", lang, words=words, name=within) if within
                         else render("browse_none", lang, words=words))
            if picks.hidden_note and picks.hidden_note not in (*notes, *lines) and _shown(picks.hidden, spot, names, picks.split):
                lines.append(picks.hidden_note)     # what the search would have found, and why it is not offered
    elif not entries:
        lines.append(render("browse_empty", lang))
    return lines


def rows(picks, spot, lang, title, notes, above, after, choose_line, page_size, buttons, ticked, many,
         layout=Layout(), space=None):
    """The lines, the spot as drawn, the entries on this page, the number of pages and the title as drawn.
    `space` is the text's room: None for one message. A whole number is that many characters for the lines as
    joined, page line and ticks' lines included, but the heading, the lines about the list, the closing lines and
    a "…" row are always kept whole (the minimum). Rows that do not fit give way to that row and stay in the
    menu (ticked ones too); the list's note gets what is left."""
    if space is not None and (type(space) is not int or space < 0):
        raise ValueError("listing space is None or a number of characters, 0 or more")
    names = dict(picks.categories)
    if spot.category and spot.category not in names:
        spot = spot._replace(category="", page=0, room=0)  # the list no longer offers it: show every category
    entries = list(picks.entries) if layout.filtered else _shown(picks.entries, spot, names, picks.split)
    lines = list(notes)
    if not layout.filtered:
        lines.extend(_said(picks, spot, entries, names, lang, lines))      # the notes as read, even from an iterator

    def joined(parts):
        return "\n".join(localize(line, lang) for line in parts if line)

    # Partition once per filter. A transient notice coming or going must not move the page boundaries.
    # The ticks' lines go below the list: measured first as if no tick were on this page, the most they say.
    summary = (lambda here: tick_menu.lines(picks, ticked, here, lang)) if many else (lambda here: ())
    paged = layout.position
    # Measured before the pages are known: a page said in the title at its longest.
    widest = paged(max(1, len(entries)), max(1, len(entries))) if paged else title
    heading, details, tail = joined((*above, f"**{widest}**")), joined(lines), joined((*summary(()), *after))
    choose = render("ticks_choose" if many else "browse_choose", lang) if entries and choose_line else ""
    room_for_page = 2 * len(str(len(entries))) + 3 if entries and not paged else 0
    spaced, space = space, (limits.MESSAGE if space is None else space) - room_for_page
    surrounding = joined((heading, picks.note, details, choose, tail))
    if many:
        # Budget for a full off-page summary and both possible limit notices, even when initially empty.
        reserve = tick_menu.reserve(picks, ticked, lang)
        surrounding = joined((heading, picks.note, details, choose, *after, " " * reserve))
    room = spot.room or max(limits.OPTION_TEXT, space - len(surrounding))
    mark = len(tick_menu.MARK) if many else 0     # every row measured as if ticked: a tick never moves a page
    windows = limits.pages(entries, page_size, measure=lambda e: len(_listed(e)) + 1 + mark, limit=room) if not buttons else (
        limits.pages(entries, page_size))
    count = len(windows)
    page = min(spot.page, count - 1)
    spot = spot._replace(page=page, room=room)
    shown = windows[page]
    if paged:
        title = paged(page + 1, count)
        heading = joined((*above, f"**{title}**"))
    if buttons:
        buttons(shown, count, page)
        return [title], spot, shown, count, title
    tail = joined((*summary(shown), *after)) if many else tail
    # Keep all the entries and the page number. Fit the optional note into what the other lines leave.
    rows = [limits.fit((tick_menu.MARK if many and e.key in ticked else "") + _listed(e), room) for e in shown]
    page_line = f"{page+1}/{count}" if count > 1 and not paged else ""
    if spaced is not None:
        def drawn(listed, note=""):
            return [joined((heading, note, details)), *listed, choose, page_line, tail]

        def size(listed, note=""):
            return len(joined(drawn(listed, note)))
        if rows and size(rows) > spaced:
            while rows and size((*rows, limits.MARK)) > spaced:
                rows.pop()
            rows.append(limits.MARK)
        # The note fitted as it is shown: a note in two languages is longer than its English.
        note = limits.fit(localize(picks.note, lang), spaced - size(rows) - 1) if picks.note else ""
        lines = drawn(rows, note)
        return lines, spot, shown, count, title
    fixed = joined((heading, details, choose, tail))
    available = space - len(joined(rows))
    note = limits.fit(picks.note, available - len(fixed) - 1)
    before = joined((heading, note, details))
    if not many and len(fixed) > available:
        choose = limits.fit(choose, available - 2)
        tail = limits.fit(tail, (available - len(choose) - 2) // 2)
        before = limits.fit(before, available - len(joined((choose, tail))) - 1)
    lines = [before, *rows, choose, page_line, tail]

    return lines, spot, shown, count, title
