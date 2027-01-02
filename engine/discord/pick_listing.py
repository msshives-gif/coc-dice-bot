"""List and card validation, paging and controls are shared by the picker and embedded lists."""
from __future__ import annotations

from functools import partial
from zlib import crc32

import discord

from engine.discord import pick_layout, sheets, tick_menu
from engine.text import limits
from engine.table import contracts, ticks
from engine.text.i18n import localize, render
from engine.discord.pick_controls import arrows, categories, menu
from engine.discord.pick_layout import Layout, _marked

PAGE = limits.OPTIONS  # a page of the list is one select
KEY_LIMIT = 90  # an entry or category key travels in a select value (limits.OPTION_TEXT) with its prefix


def code(key, size):
    """A short number that finds the same key again after a restart. 0 stands for none."""
    return crc32(key.encode()) % (size - 1) + 1 if key else 0


def _texts(*texts):
    return all(isinstance(t, str) for t in texts)


def _entries(entries):
    return isinstance(entries, tuple) and all(
        isinstance(e, contracts.Entry) and _texts(e.key, e.label, e.line, e.category, e.words, e.disabled, e.mark)
        and 0 < len(e.key) <= KEY_LIMIT for e in entries)


def _checked(picks):
    if (not isinstance(picks, contracts.Picks) or not _entries(picks.entries) or not _entries(picks.hidden)
            or not isinstance(picks.categories, tuple)
            or not _texts(picks.title, picks.note, picks.hidden_note, picks.split)
            or not all(isinstance(c, tuple) and len(c) == 2 and _texts(*c)
                       and 0 < len(c[0]) <= KEY_LIMIT for c in picks.categories)
            or len({e.key for e in picks.entries}) != len(picks.entries) or len(picks.categories) > PAGE):
        raise TypeError("pick_list must return Picks of text, with at most 25 categories")
    if picks.many is not None:
        ticks.checked(picks.many)
    return picks


def _card(card):
    """A card's lines alone stand for a card offering the shared Take."""
    if card is None:
        return None
    if isinstance(card, tuple):
        card = contracts.Card(card)
    kinds = [kind for kind, _ in card.actions] if isinstance(card, contracts.Card) and isinstance(card.actions, tuple) \
        and all(isinstance(pair, tuple) and len(pair) == 2 and _texts(*pair) for pair in card.actions) else None
    if (kinds is None or not isinstance(card.lines, tuple) or not _texts(card.notice, *card.lines)
            or not all(kinds) or len(set(kinds)) != len(kinds) or len(kinds) > 5
            or not all(label for kind, label in card.actions if kind != "take")
            or not all(isinstance(group, tuple) and _texts(*group) and set(group) <= set(kinds)
                       for group in (card.greyed, card.danger))):
        raise TypeError("pick_card must return text lines, a Card of text whose greyed and red buttons it offers, or None")
    return card


def _found(code_wanted, keys, size):
    """The one key a restored code names. An ambiguous code finds nothing."""
    found = [key for key in keys if code(key, size) == code_wanted]
    return found[0] if len(found) == 1 else ""


def listing(view, picks, spot, lang, *, title, move, search, pick=None, notes=(), above=(), after=(),
            choose_line=True, page_size=PAGE, buttons=None, address=None, raw_pick=None, disabled=False,
            ticked=(), tick=None, transition=False, layout=None, space=None, drawn=None):
    """Draw one page of a list on `view`: the entries' select, the categories, Search, Clear search, and Previous
    and Next when it has pages. Returns the screen's lines and the spot as drawn.

    `above` is drawn above the heading, `notes` below the list's own note and `after` below the list. The entries
    of a page take what one message has room for once those, the heading, the note, the counts and the page number
    are drawn; `space` gives another room, in characters (pick_layout.rows). A `layout` (pick_layout.Layout)
    places and captions the controls for a screen of the host's own; `drawn`, a dict, is emptied and then
    gets each control by name.
    The callbacks are the screen's own, each awaited with the interaction: `move(spot)` for every change of
    category, page or search, `search(spot)` to ask for words (`ask_words`), and `pick(key)` for an entry chosen,
    or None to open its card through `move`. Omit Search by passing None. A short list can instead use a
    button per entry with `buttons(shown, count, page)` to draw the buttons and arrows. The list's own controls never write.
    A list ticked several at a time (Picks.many) passes `ticked`, the keys ticked now, and `tick(interaction,
    ticked)`, which the menu and Clear ticks call with the ticks after the press; the screen keeps them and draws
    itself again, and saves them with a button of its own. A caller drawing its own screen must carry the
    origin revision and claim its edition across all moves and submissions. Use transition=True to get the
    shown and selected keys for rechecking against current bounds (tick_menu.read)."""
    layout = layout or Layout()
    if drawn is not None:
        drawn.clear()       # this draw's controls only, never a previous draw's
    many = picks.many if tick is not None else None
    if tick is None and picks.many is not None:
        raise TypeError("Picks.many needs a tick callback")
    if tick is not None and many is None:
        raise TypeError("tick needs a list ticked several at a time (Picks.many)")
    if many:
        _checked(picks)
        if not 1 <= page_size <= PAGE or buttons:
            raise ValueError("Multi-pick listing needs a menu and page_size 1 to 25")
    lines, spot, shown, count, title = pick_layout.rows(picks, spot, lang, title, notes, above, after, choose_line,
                                                        page_size, buttons, ticked, many, layout, space)
    if buttons:
        return lines, spot
    row, add = layout.rows.get, partial(sheets.Controls.add, view)

    async def chosen(interaction, value):
        if raw_pick is not None:
            return await raw_pick(interaction, value)
        if pick is not None:
            return await pick(interaction, value[2:])
        return await move(interaction, spot._replace(entry=value[2:]))

    def tag(key, item):
        if address:
            item.custom_id = address(key)
        if drawn is not None:
            drawn[key] = item

    if shown:
        options = [(e.key if many else f"e:{e.key}", _marked(e), " · ".join(p for p in (e.disabled, e.line) if p))
                   for e in shown]
        tag("entry", menu(view, options, title, tick if many else chosen, many=many, ticked=ticked,
                          disabled=disabled, transition=transition, row=row("entry")))
    if picks.categories:
        menus = categories(view, picks.categories, spot, lang, move, layout)
        if drawn is not None:
            drawn["category"], drawn["every"] = menus
    if search:
        caption, emoji = layout.search or (render("browse_search", lang), None)
        tag("search", add(caption, partial(search, there=spot), row=row("search"), emoji=emoji))
    if spot.words and layout.clear:
        tag("clear", add(render("browse_clear", lang), partial(move, there=spot._replace(words="", page=0, room=0)),
                         row=row("clear")))
    labels = layout.arrows or (render("sheets_previous", lang), render("sheets_next", lang))
    for key, button in zip(("previous", "next"), arrows(view, spot, count, move, labels, row=(row("previous"), row("next")))):
        tag(key, button)
    if many:
        async def cleared(interaction):
            await tick(interaction, tick_menu.Replacement(ticked, ()) if transition else ())
        tag("clear_ticks", add(render("ticks_clear", lang), cleared, disabled=disabled or not ticked,
                               row=row("clear_ticks")))
    return lines, spot


def card_actions(view, card, lang, callback, *, blocked=False):
    """Draw the actions this card has, including those it cannot use right now."""
    for kind, name in card.actions:
        greyed = kind in card.greyed or (kind == "take" and blocked)
        style = discord.ButtonStyle.success if kind in card.commit else discord.ButtonStyle.secondary
        view.add(localize(name, lang) or render("browse_take", lang), callback(kind), disabled=greyed,
                 style=discord.ButtonStyle.danger if kind in card.danger else style)
