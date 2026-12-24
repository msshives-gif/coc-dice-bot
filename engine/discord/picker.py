"""A list to choose from, opened from a sheet section: search, categories, pages, a card and Take.

The game supplies the whole list (`contracts.pick_list`) and one entry's card (`contracts.pick_card`).
The picker searches, filters and pages it. Take submits the section's "take" change against the sheet
revision the card showed, so a stale card never writes. The ID carries the section, the category, the
page and the chosen entry as short codes; a typed search lives only in memory and a restart says so.
"""
from __future__ import annotations

import re
from functools import partial
from typing import NamedTuple
from zlib import crc32

import discord

from engine.discord import announcer, replies, screen_tags, sheets
from engine.text import limits
from engine.storage.connection import get_conn
from engine.storage.generation import BARE_LIMIT
from engine.table import contracts
from engine.table.records import Viewer
from engine.text.i18n import localize, render
from engine.text.post_text import escape_markdown

PAGE = limits.OPTIONS  # a page of the list is one select
KEY_LIMIT = 90  # an entry or category key travels in a select value (limits.OPTION_TEXT) with its prefix
_TAG = re.compile(r"screen:jpick:([1-9][0-9]{0,19}):([1-9][0-9]{0,18}):([1-9][0-9]{0,19})\.([0-9]{1,5})"
                  r"(?:\.([0-9]{1,4})\.(0|[1-9][0-9]{0,3})\.([0-9]{1,8}))?:[0-9a-f]{1,32}")
TEXT_LIMIT = 1800  # one page of the list stays in one message, with room for the notes


def code(key, size):
    """A short number that finds the same key again after a restart. 0 stands for none."""
    return crc32(key.encode()) % (size - 1) + 1 if key else 0


class Spot(NamedTuple):
    """Where the picker is. The section that opened it is also where Take and Cancel return."""
    place: sheets.Place
    category: str = ""
    page: int = 0
    entry: str = ""
    words: str = ""


def _tag(view, it, character, spot):
    """The longest IDs give up the entry, then the page and category. The section, and whether a search was
    typed, always fit: the search rides on the section's code (10000 added)."""
    cat, entry = code(spot.category, 10**4), code(spot.entry, 10**8)
    page = spot.page if spot.page < 10**4 else 0
    head = f"{it.user.id}.{spot.place.code + 10**4 * bool(spot.words)}"
    detail = next(text for text in (f"{head}.{cat}.{page}.{entry}", f"{head}.{cat}.{page}.0", head)
                  if screen_tags.fits("jpick", it.channel_id, character, text))
    return screen_tags.tag(view, "jpick", character, detail, ctx=it)


def _checked(picks):
    if (not isinstance(picks, contracts.Picks) or not isinstance(picks.entries, tuple)
            or not isinstance(picks.categories, tuple) or not isinstance(picks.title, str)
            or not isinstance(picks.note, str)
            or not all(isinstance(e, contracts.Entry) and all(isinstance(t, str) for t in (e.key, e.label, e.line, e.category))
                       and 0 < len(e.key) <= KEY_LIMIT for e in picks.entries)
            or not all(isinstance(c, tuple) and len(c) == 2 and all(isinstance(t, str) for t in c)
                       and 0 < len(c[0]) <= KEY_LIMIT for c in picks.categories)
            or len({e.key for e in picks.entries}) != len(picks.entries) or len(picks.categories) > PAGE):
        raise TypeError("pick_list must return Picks of text, with at most 25 categories")
    return picks


def _card(lines):
    if lines is not None and (not isinstance(lines, tuple) or not all(isinstance(t, str) for t in lines)):
        raise TypeError("pick_card must return text lines or None")
    return lines


def _section(tx, viewer, place):
    pages = sheets._pages(tx, viewer)
    if place.page not in pages:
        return None
    page = sheets._view_page(tx, viewer, pages.index(place.page))[0]
    return next((s for s in page.sections if s.key == place.section and s.pick), None)


def _found(code_wanted, keys, size):
    """The one key a restored code names. An ambiguous code finds nothing."""
    found = [key for key in keys if code(key, size) == code_wanted]
    return found[0] if len(found) == 1 else ""


def _matches(entry, words, names):
    text = " ".join((entry.label, entry.line, names.get(entry.category, ""))).casefold()
    return all(word in text for word in words.casefold().split())


def _draw(it, character, spot=None, *, restore=None):
    """Draw the list, or the chosen entry's card. To restore, pass (section, category, page, entry, value) codes."""
    viewer = Viewer(str(it.user.id), character)
    with get_conn(it.client.db_path) as tx:
        lang = replies.language(tx, it)
        gone = render("action_gone", lang), None
        if not sheets._owned(tx, viewer):
            return gone
        if restore:
            place = sheets._find(tx, viewer, restore[0], 0, 0)
            if place is None or contracts.restore_screen(tx, "pick", str(restore[2]), viewer, "private") is None:
                return gone
            spot = Spot(place, page=restore[2])
        # Read before the list: a write in between makes the card stale, never current.
        revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (character,)).fetchone()
        section = _section(tx, viewer, spot.place)
        if section is None:
            return gone
        picks = _checked(contracts.pick_list(tx, section.pick, character, viewer))
        names = dict(picks.categories)
        if spot and spot.category and spot.category not in names:
            spot = spot._replace(category="", page=0)  # the list no longer offers it: show every category
        if restore:
            category = _found(restore[1], names, 10**4)
            entry = _found(restore[3], (e.key for e in picks.entries), 10**8)
            value = restore[4] or ""
            if value.startswith("c:"):
                category, entry = (value[2:] if value[2:] in names else ""), ""
                spot = spot._replace(page=0)
            elif value.startswith("e:"):
                entry = value[2:]
            spot = spot._replace(category=category, entry=entry)
        notes = []
        card = None
        if spot.entry:
            card = _card(contracts.pick_card(tx, section.pick, spot.entry, character, viewer))
            if card is None:
                notes.append(render("browse_gone", lang))
                spot = spot._replace(entry="")
    title = localize(picks.title or section.title, lang)
    if card is not None:
        return _card_screen(it, character, spot, section, card, revision, title, lang)
    return _list_screen(it, character, spot, section, picks, names, notes, title, lang)


def _listed(entry):
    return entry.label + (f" · {entry.line}" if entry.line else "")


def _list_screen(it, character, spot, section, picks, names, notes, title, lang):
    entries = [e for e in picks.entries if (not spot.category or e.category == spot.category)
               and _matches(e, spot.words, names)]
    # A page holds what one menu holds and what the message has room for, so every page shows each entry's line.
    windows = limits.pages(entries, PAGE, measure=lambda e: len(_listed(e)) + 1, limit=TEXT_LIMIT)
    count = len(windows)
    page = min(spot.page, count - 1)
    spot = spot._replace(page=page)
    shown = windows[page]
    lines = [f"**{title}**", picks.note, *notes]
    if spot.category:
        lines.append(render("browse_category", lang, name=escape_markdown(names[spot.category])))
    if spot.words:
        words = escape_markdown(spot.words)
        lines.append(render("browse_found", lang, count=len(entries), words=words) if entries
                     else render("browse_none", lang, words=words))
    elif not entries:
        lines.append(render("browse_empty", lang))
    lines += [limits.fit(_listed(e), TEXT_LIMIT) for e in shown]     # one entry alone longer than a page: fitted
    if shown:
        lines.append(render("browse_choose", lang))
    lines.append(f"{page+1}/{count}" if count > 1 else "")
    lines.append(section.full)
    view = sheets.Controls(it)
    move = partial(show, character=character)
    if shown:
        view.choose_keys([(f"e:{e.key}", e.label, e.line) for e in shown], "", title,
                         lambda interaction, value: move(interaction, spot=spot._replace(entry=value[2:])))
    if picks.categories:
        # One select holds 25 options: with a full set of categories, "every category" becomes a button.
        every = [("c:", render("browse_all", lang), "")] if len(picks.categories) < PAGE else []
        view.choose_keys(every + [(f"c:{key}", label, "") for key, label in picks.categories], f"c:{spot.category}",
                         render("browse_all", lang), lambda interaction, value: move(interaction, spot=spot._replace(
                             category=value[2:], page=0, entry="")))
        if not every and spot.category:
            view.add(render("browse_all", lang), partial(move, spot=spot._replace(category="", page=0, entry="")))
    view.add(render("browse_search", lang), partial(_search, character=character, spot=spot))
    if spot.words:
        view.add(render("browse_clear", lang), partial(move, spot=spot._replace(words="", page=0)))
    if page:
        view.add(render("sheets_previous", lang), partial(move, spot=spot._replace(page=page-1)))
    if page + 1 < count:
        view.add(render("sheets_next", lang), partial(move, spot=spot._replace(page=page+1)))
    if section.form and section.add and sheets._uses("sheet_edit"):   # "Type it" is the section's form
        view.add(render("browse_type", lang), partial(sheets.edit, character=character, form_key=section.form,
                                                       place=spot.place._replace(row=0)), disabled=bool(section.full))
    view.add(render("action_cancel", lang), partial(sheets.show, character=character, key="rows", place=spot.place))
    text = "\n".join(localize(line, lang) for line in lines if line)
    return text, _tag(view, it, character, spot)


def _card_screen(it, character, spot, section, card, revision, title, lang):
    lines = [f"**{title}**", *card, section.full]
    view = sheets.Controls(it)
    take = contracts.Change("take", character, (), "", {"section": spot.place.section, "list": section.pick,
                                                        "entry": spot.entry})
    # The entry may have changed by now, so the write holds only for the sheet this card was drawn against.
    view.add(render("browse_take", lang), partial(sheets.change, change=take, revision=revision,
                                                  screen=spot.place._replace(row=0)), disabled=bool(section.full))
    view.add(render("browse_back", lang), partial(show, character=character, spot=spot._replace(entry="")))
    view.add(render("action_cancel", lang), partial(sheets.show, character=character, key="rows", place=spot.place))
    text = "\n".join(localize(line, lang) for line in lines if line)
    return text, _tag(view, it, character, spot)


async def show(it, character, *, spot):
    """Show the picker at this spot after checking ownership."""
    return await replies.screen(it, *_draw(it, character, spot))


class SearchForm(announcer.Modal):
    def __init__(self, it, character, spot, lang):
        super().__init__(title=limits.fit(render("browse_search_title", lang), limits.FORM_TITLE, separators=()), timeout=900)
        self.owner_id, self.channel = it.user.id, it.channel_id
        self.character, self.spot = character, spot
        self.words = self.add_text(limits.fit(render("browse_search_words", lang), limits.FORM_LABEL, separators=()), spot.words or None, required=True,
                                   max_length=100)
        _tag(self, it, character, spot)

    async def on_submit(self, interaction):
        if not await sheets._allowed(interaction, self.owner_id, self.channel):
            return
        words = " ".join(str(self.words.value or "").split())
        await show(interaction, self.character, spot=self.spot._replace(words=words, page=0, entry=""))

    async def on_error(self, interaction, error):
        await replies.reply_error(interaction, error, interaction.client.db_path)


async def _search(it, *, character, spot):
    lang = replies.language(it.client.db_path, it)
    await it.response.send_modal(SearchForm(it, character, spot, lang))


async def restore(it, custom):
    """A stale picker control reopens the picker where it was. It never takes an entry by itself."""
    lang = replies.language(it.client.db_path, it)
    match = _TAG.fullmatch(custom) if len(custom) <= BARE_LIMIT else None
    if not match:
        return await replies.private(it, render("action_gone", lang))
    channel, character, user, section = map(int, match.groups()[:4])
    searched, section = section >= 10**4, section % 10**4
    category, page, entry = (int(match[5]), int(match[6]), int(match[7])) if match[5] else (0, 0, 0)
    modal = it.type is discord.InteractionType.modal_submit
    kind = None if modal else it.data.get("component_type")
    values = it.data.get("values") if kind == 3 else None
    picked = (isinstance(values, list) and len(values) == 1 and isinstance(values[0], str)
              and values[0][:2] in ("c:", "e:") and len(values[0]) <= KEY_LIMIT + 2)
    if ((not modal and (it.type is not discord.InteractionType.component or kind not in (2, 3)
                        or (kind == 3 and not picked)))
            or max(channel, user) >= 2**64 or character >= 2**63):
        return await replies.private(it, render("action_gone", lang))
    if await sheets._allowed(it, user, channel):
        text, view = _draw(it, character, restore=(section, category, page, entry, values[0] if picked else None))
        notes = []
        if view and searched and not (picked and values[0].startswith("e:")):  # a card needs no search
            notes.append(render("browse_lost", lang))
        # The ID cannot say which button was pressed, or what a form held, so say that nothing was done.
        if view and not picked:
            notes.append(render("action_again", lang))
        return await replies.private(it, "\n".join((*notes, text)), view)
