"""The picker's select and page turns, also for lists embedded in a host's own rows."""
from functools import partial

from engine.discord import sheets, tick_menu
from engine.text import limits


def window(items, page, *, size=limits.OPTIONS, selected=None, measure=None, limit=None):
    """One select, optionally also bounded by a field. An existing choice anchors the page."""
    pages = limits.pages(items, size, measure=measure, limit=limit)
    page = limits.page_of(pages, selected) if selected is not None else min(max(page, 0), len(pages) - 1)
    return pages[page], page, len(pages)


def page_menu(view, options, title, pick, *, row, spot, move, labels, position, group=1):
    """One row left. Reserve two option slots for turns only when the list overflows. Options that come in
    groups (say two actions per entry) keep each group on one page."""
    size = limits.OPTIONS
    shown, page, count = window(options, spot.page, size=size if len(options) <= size else (size - 2) // group * group)
    turns = {}
    if count > 1:
        title += position(page + 1, count)
        if any(k in ("<", ">") for k, _, _ in options):
            raise ValueError("page_menu reserves the keys < and > for page turns")
        for key, delta, caption in zip(("<", ">"), (-1, 1), labels):
            if 0 <= page + delta < count:
                turns[key] = spot._replace(page=page + delta)
                shown += ((key, caption, ""),)

    async def chosen(it, key):
        if key in turns:
            return await move(it, turns[key])
        return await pick(it, key)

    return menu(view, shown, title, chosen, row=row)


def menu(view, options, title, chosen, *, row=None, selected="", many=None, ticked=(),
         embedded=False, transition=False, disabled=False):
    """Options are (key, label, line). Embedded lists use host keys unchanged and own the overall bound."""
    if not 1 <= len(options) <= limits.OPTIONS:
        raise ValueError("picker menu requires 1 to 25 entries on this page")
    if many:
        return tick_menu.menu(view, options, many, ticked, title, chosen, row=row, disabled=disabled,
                              transition=transition, page_only=embedded)
    select = sheets.Controls.choose_keys(view, options, selected, title, chosen, row=row)
    select.disabled = disabled
    return select


def arrows(view, spot, count, move, labels, *, row=None):
    buttons = []
    if count > 1:
        for delta, text in zip((-1, 1), labels):
            index = spot.page + delta
            target = spot._replace(page=min(max(index, 0), count - 1))
            buttons.append(sheets.Controls.add(view, text, partial(move, there=target), row=row,
                                      disabled=index != target.page))
    return buttons


def embedded(view, spot, options, title, pick, *, row, move, pages, labels, turns_row,
             categories=(), category_title="", search=None, search_label="", clear_label="",
             many=None, ticked=()):
    """One page of a host-filtered list. The host supplies its ranked results, search form, summary
    and Clear ticks action. Category and search replace one another. Page turns keep the filter."""
    category = entries = None
    if categories:
        def change(it, key):
            return move(it, spot._replace(category=key, words="", page=0))
        category = menu(view, categories, category_title, change, selected=spot.category, row=0)
    if options:
        entries = menu(view, options, title, pick, row=row, many=many, ticked=ticked, embedded=True)
    if search:
        sheets.Controls.add(view, search_label, search, emoji="🔎", row=2)
    if spot.category or spot.words:
        sheets.Controls.add(view, clear_label, partial(move, there=spot._replace(
            category="", words="", page=0)), row=2)
    arrows(view, spot, pages, move, labels, row=turns_row)
    return category, entries
