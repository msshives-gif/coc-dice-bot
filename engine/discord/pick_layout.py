"""Filter and partition a list once, keeping tick summaries outside the row budget."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

from engine.discord import tick_menu
from engine.text import limits
from engine.text.i18n import localize, render
from engine.text.post_text import escape_markdown


_SPACE = ContextVar("listing_space", default=None)


@contextmanager
def space(text):
    """Lay out the listings drawn inside this block for `text` characters instead of one message: for a host that
    puts the lines in a larger field (an embed description), after its own lines."""
    token = _SPACE.set(text)
    try:
        yield
    finally:
        _SPACE.reset(token)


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


def rows(picks, spot, lang, title, notes, above, after, choose_line, page_size, buttons, ticked, many):
    names = dict(picks.categories)
    if spot.category and spot.category not in names:
        spot = spot._replace(category="", page=0, room=0)  # the list no longer offers it: show every category
    entries = _shown(picks.entries, spot, names, picks.split)
    lines = list(notes)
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
            if picks.hidden_note and picks.hidden_note not in lines and _shown(picks.hidden, spot, names, picks.split):
                lines.append(picks.hidden_note)     # what the search would have found, and why it is not offered
    elif not entries:
        lines.append(render("browse_empty", lang))

    def joined(parts):
        return "\n".join(localize(line, lang) for line in parts if line)

    # Partition once per filter. A transient notice coming or going must not move the page boundaries.
    # The ticks' lines go below the list: measured first as if no tick were on this page, the most they say.
    summary = (lambda here: tick_menu.lines(picks, ticked, here, lang)) if many else (lambda here: ())
    heading, details, tail = joined((*above, f"**{title}**")), joined(lines), joined((*summary(()), *after))
    choose = render("ticks_choose" if many else "browse_choose", lang) if entries and choose_line else ""
    space = (_SPACE.get() or limits.MESSAGE) - (2 * len(str(len(entries))) + 3 if entries else 0)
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
    if buttons:
        buttons(shown, count, page)
        return [title], spot, shown, count
    tail = joined((*summary(shown), *after)) if many else tail
    # Keep all the entries and the page number. Fit the optional note into what the other lines leave.
    rows = [limits.fit((tick_menu.MARK if many and e.key in ticked else "") + _listed(e), room) for e in shown]
    fixed = joined((heading, details, choose, tail))
    if _SPACE.get() is not None and not many and rows and len(fixed) > space - len(joined(rows)):
        # Inside space(): the heading and the closing line stay, and rows the text cannot hold stay in the menu,
        # marked as left out. Outside it a list keeps its rows and trims the lines around them, as before.
        while rows and len(fixed) > space - len(joined((*rows, limits.MARK))):
            rows.pop()
        rows.append(limits.MARK)
    available = space - len(joined(rows))
    note = limits.fit(picks.note, available - len(fixed) - 1)
    before = joined((heading, note, details))
    if not many and len(fixed) > available:
        choose = limits.fit(choose, available - 2)
        tail = limits.fit(tail, (available - len(choose) - 2) // 2)
        before = limits.fit(before, available - len(joined((choose, tail))) - 1)
    lines = [before, *rows, choose, f"{page+1}/{count}" if count > 1 else "", tail]

    return lines, spot, shown, count
