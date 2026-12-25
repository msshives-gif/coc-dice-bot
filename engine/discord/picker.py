"""A list to choose from: search, categories, pages, a card and Take.

The picker opens from a sheet section that names a list (`contracts.Section.pick`), or from a screen of the game's
own that registers a `Host`. The game supplies the whole list (`contracts.pick_list`) and one entry's card
(`contracts.pick_card`); the picker searches, filters and pages it. Take, and any other button the card names, is
sent against the revision the card showed, so a stale card never writes: from a section as the section's change,
from a host to the host's own take, after the picker has read the card and the revision again under the write.
The ID carries what opened the picker, the category, the page and the chosen entry as short codes; a typed search
lives only in memory and a restart says so. A screen that keeps its own state in memory (a question before a roll)
draws its list with `listing` and `ask_words`, and gets the same search, categories and pages.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import NamedTuple
from zlib import crc32

import discord

from engine.storage import builds
from engine.config import GAME
from engine.errors import CharacterError
from engine.discord import announcer, controls, replies, screen_tags, sheets
from engine.text import limits, refusals
from engine.storage.connection import get_conn
from engine.storage.generation import BARE_LIMIT
from engine.storage.one_tx import one_tx
from engine.table import contracts
from engine.table.records import Viewer
from engine.text.i18n import localize, render
from engine.text.post_text import escape_markdown

PAGE = limits.OPTIONS  # a page of the list is one select
KEY_LIMIT = 90  # an entry or category key travels in a select value (limits.OPTION_TEXT) with its prefix
_TAG = re.compile(r"screen:jpick:([1-9][0-9]{0,19}):([1-9][0-9]{0,18}):([1-9][0-9]{0,19})\.([0-9]{1,5})"
                  r"(?:\.([0-9]{1,4})\.(0|[1-9][0-9]{0,3})\.([0-9]{1,8}))?:[0-9a-f]{1,32}")
# What opened the picker, in its ID: a section's code below this, a host's code plus this from here on, up to
# twice this. Either gains 10000 while a search is held.
HOST_CODES = 2 * 10**4


def code(key, size):
    """A short number that finds the same key again after a restart. 0 stands for none."""
    return crc32(key.encode()) % (size - 1) + 1 if key else 0


@dataclass(frozen=True)
class Host:
    """A screen of the game's own that opens the picker on one of its lists, and where the picker goes back to.

    The key's code is stored in every ID the picker draws for it, so keep the key stable. The game supplies:
    `revision(tx, character) -> int`, the version a card is taken against (its own sheet revision);
    `take(tx, viewer, entry, kind, revision) -> result`, the write of Take or another of the card's buttons, inside
    the picker's write transaction after the card and the revision were read again; `revision` is the one the card
    was drawn at, for the game's own stale-screen guard (raise a CharacterError to refuse);
    `taken(interaction, character, result)`, the screen after it; `back(interaction, character)`, the way back.
    Optional: `type_it(interaction, character)`, the game's own form for an entry not on the list (drawn as the shared
    "Type it"), `back_label`, a text key naming where the way back goes (the shared Cancel otherwise), and
    `full(tx, viewer)`, the reason Type it is unavailable, or an empty string."""
    key: str
    list: str  # the list key pick_list and pick_card read
    revision: Callable
    take: Callable
    taken: Callable
    back: Callable
    type_it: Callable | None = None
    back_label: str = ""
    full: Callable | None = None

    @property
    def code(self):
        return crc32(f"host\n{self.key}".encode()) % 10**4


HOSTS: dict[str, Host] = {}


def _same(one, other):
    """Only plain module functions can be equivalent after re-import. Other callbacks carry instance state."""
    return (one.key, one.list, one.back_label) == (other.key, other.list, other.back_label) and all(
        controls.same_callback(getattr(one, part), getattr(other, part)) for part in ("revision", "take", "taken", "back", "type_it", "full"))


def host(found: Host) -> Host:
    """Register a game's screen that opens the picker. Two hosts with one code would find nothing after a restart,
    and a second, different host under a key already taken would take its IDs over: either stops the import."""
    clash = next((other.key for other in HOSTS.values() if other.code == found.code and other.key != found.key), None)
    if not found.key or clash is not None:
        raise ValueError(f"Picker host {found.key!r} would share its code with {clash!r}")
    if found.key in HOSTS and not _same(HOSTS[found.key], found):
        raise ValueError(f"Picker host {found.key!r} is registered already")
    HOSTS[found.key] = found
    return found


class Spot(NamedTuple):
    """Where the picker is. `place` opened it and is where Take and Cancel return: a section's sheets.Place, or a
    host's key. A screen that draws the list itself (`listing`) may leave it None."""
    place: object = None
    category: str = ""
    page: int = 0
    entry: str = ""
    words: str = ""
    room: int = 0  # entry budget held through page turns, even after a transient notice disappears


def _hosted(spot):
    return isinstance(spot.place, str)


def _tag(view, it, character, spot):
    """The longest IDs give up the entry, then the page and category. What opened the picker, and whether a search
    was typed, always fit: the search rides on that code (10000 added)."""
    cat, entry = code(spot.category, 10**4), code(spot.entry, 10**8)
    page = spot.page if spot.page < 10**4 else 0
    where = HOST_CODES + HOSTS[spot.place].code if _hosted(spot) else spot.place.code
    head = f"{builds.owner(it.user.id)}.{where + 10**4 * bool(spot.words)}"
    detail = next(text for text in (f"{head}.{cat}.{page}.{entry}", f"{head}.{cat}.{page}.0", head)
                  if screen_tags.fits("jpick", it.channel_id, character, text))
    return screen_tags.tag(view, "jpick", character, detail, ctx=it)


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
    return picks


def _card(card):
    """A card's lines alone stand for a card offering the shared Take."""
    if card is None:
        return None
    if isinstance(card, tuple):
        card = contracts.Card(card)
    kinds = [kind for kind, _ in card.actions] if isinstance(card, contracts.Card) and isinstance(card.actions, tuple) \
        and all(isinstance(pair, tuple) and len(pair) == 2 and _texts(*pair) for pair in card.actions) else None
    if (kinds is None or not isinstance(card.lines, tuple) or not _texts(*card.lines)
            or not all(kinds) or len(set(kinds)) != len(kinds) or len(kinds) > 5
            or not all(label for kind, label in card.actions if kind != "take")
            or not all(isinstance(group, tuple) and _texts(*group) and set(group) <= set(kinds)
                       for group in (card.greyed, card.danger))):
        raise TypeError("pick_card must return text lines, a Card of text whose greyed and red buttons it offers, or None")
    return card


def _section(tx, viewer, place):
    pages = sheets._pages(tx, viewer)
    if place.page not in pages:
        return None
    page = sheets._view_page(tx, viewer, pages.index(place.page))[0]
    return next((s for s in page.sections if s.key == place.section and s.pick), None)


class _Frame(NamedTuple):
    """What the place that opened the picker gives it: the list, the revision a card is taken against, the title
    to fall back on, the "list is full" line, its typed form, the way back and the key of its label."""
    list: str
    revision: int
    title: str = ""
    full: str = ""
    type_it: Callable | None = None
    cancel: Callable | None = None
    back_label: str = "action_cancel"


def _frame(tx, viewer, place):
    character = viewer.character
    if isinstance(place, str):
        found = HOSTS.get(place)
        if found is None:
            return None
        return _Frame(found.list, found.revision(tx, character),
                      type_it=partial(_type_it, character=character, key=place) if found.type_it and sheets._uses("sheet_edit") else None,
                      cancel=partial(_back, character=character, key=place),
                      back_label=found.back_label or "action_cancel")
    section = _section(tx, viewer, place)
    if section is None:
        return None
    revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (character,)).fetchone()
    type_it = (partial(sheets.edit, character=character, form_key=section.form, place=place._replace(row=0))
               if section.form and section.add and sheets._uses("sheet_edit") else None)
    return _Frame(section.pick, revision, section.title, section.full, type_it,
                  partial(sheets.show, character=character, key="rows", place=place))


def _found(code_wanted, keys, size):
    """The one key a restored code names. An ambiguous code finds nothing."""
    found = [key for key in keys if code(key, size) == code_wanted]
    return found[0] if len(found) == 1 else ""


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


def _restored_place(tx, viewer, where):
    """What a restored ID's code names: a host's key, a section's place, or None."""
    if isinstance(where, str):
        return where if where in HOSTS else None
    if not GAME.uses("pick_screens"):
        return None
    return sheets._find(tx, viewer, where, 0, 0)


def _draw(it, character, spot=None, *, restore=None, above=()):
    """Draw the list, or the chosen entry's card, with the lines `above` it. To restore, pass (host key or section
    code, category, page, entry, value) codes."""
    notes = []
    with get_conn(it.client.db_path) as tx:
        lang = replies.language(tx, it)
        viewer = Viewer(str(builds.owner(it.user.id)), character, lang)
        gone = render("action_gone", lang), None
        if not sheets._owned(tx, viewer):
            return gone
        if restore:
            place = _restored_place(tx, viewer, restore[0])
            if place is None or (not isinstance(place, str)
                                 and contracts.restore_screen(tx, "pick", str(restore[2]), viewer, "private") is None):
                return gone
            spot = Spot(place, page=restore[2])
        # Read before the list: a write in between makes the card stale, never current.
        frame = _frame(tx, viewer, spot.place)
        if frame is None:
            return gone
        picks = _checked(contracts.pick_list(tx, frame.list, character, viewer))
        names = dict(picks.categories)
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
        card = None
        if spot.entry:
            card = _card(contracts.pick_card(tx, frame.list, spot.entry, character, viewer))
            if card is None:
                notes.append(render("browse_gone", lang))
                if picks.hidden_note and any(e.key == spot.entry for e in picks.hidden):
                    notes.append(picks.hidden_note)     # the game's reason it is not on the list now
                spot = spot._replace(entry="")
        if card is None and _hosted(spot) and (full := HOSTS[spot.place].full):
            frame = frame._replace(full=full(tx, viewer))
    title = localize(picks.title or frame.title, lang)
    if card is not None:
        reason = next((e.disabled for e in picks.entries if e.key == spot.entry), "")
        return _card_screen(it, character, spot, frame, card, reason, title, lang, above)
    return _list_screen(it, character, spot, frame, picks, notes, title, lang, above)


def _marked(entry):
    return f"{entry.mark} {entry.label}" if entry.mark else entry.label


def _listed(entry):
    return " · ".join(part for part in (_marked(entry), entry.disabled, entry.line) if part)


def listing(view, picks, spot, lang, *, title, move, search, pick=None, notes=(), above=(), after=(),
            choose_line=True, page_size=PAGE, buttons=None, address=None, raw_pick=None, disabled=False):
    """Draw one page of a list on `view` (a sheets.Controls): the entries' select, the categories, Search, Clear
    search, and Previous and Next when it has pages. Returns the screen's lines and the spot as drawn.

    `above` is drawn above the heading, `notes` below the list's own note and `after` below the list. The entries
    of a page take what one message has room for once those, the heading, the note, the counts and the page number
    are drawn.
    The callbacks are the screen's own, each awaited with the interaction: `move(spot)` for every change of
    category, page or search, `search(spot)` to ask for words (`ask_words`), and `pick(key)` for an entry chosen,
    or None to open its card through `move`. Omit Search by passing None. A short list can instead use a
    button per entry with `buttons(shown, count, page)` to draw the buttons and arrows. The list's own controls never write."""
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
    heading, details, tail = joined((*above, f"**{title}**")), joined(lines), joined(after)
    choose = render("browse_choose", lang) if entries and choose_line else ""
    space = limits.MESSAGE - (2 * len(str(len(entries))) + 3 if entries else 0)
    surrounding = joined((heading, picks.note, details, choose, tail))
    room = spot.room or max(limits.OPTION_TEXT, space - len(surrounding))
    windows = limits.pages(entries, page_size, measure=lambda e: len(_listed(e)) + 1, limit=room) if not buttons else (
        limits.pages(entries, page_size))
    count = len(windows)
    page = min(spot.page, count - 1)
    spot = spot._replace(page=page, room=room)
    shown = windows[page]
    if buttons:
        buttons(shown, count, page)
        return [title], spot
    # Keep all the entries and the page number. Fit the optional note into what the other lines leave.
    rows = [limits.fit(_listed(e), room) for e in shown]
    available = space - len(joined(rows))
    fixed = joined((heading, details, choose, tail))
    note = limits.fit(picks.note, available - len(fixed) - 1)
    before = joined((heading, note, details))
    if len(fixed) > available:
        choose = limits.fit(choose, available - 2)
        tail = limits.fit(tail, (available - len(choose) - 2) // 2)
        before = limits.fit(before, available - len(joined((choose, tail))) - 1)
    lines = [before, *rows, choose, f"{page+1}/{count}" if count > 1 else "", tail]

    async def chosen(interaction, value):
        if raw_pick is not None:
            return await raw_pick(interaction, value)
        if pick is not None:
            return await pick(interaction, value[2:])
        return await move(interaction, spot._replace(entry=value[2:]))

    def tag(key, item):
        if address:
            item.custom_id = address(key)

    if shown:
        select = view.choose_keys([(f"e:{e.key}", _marked(e), " · ".join(p for p in (e.disabled, e.line) if p)) for e in shown],
                                  "", title, chosen)
        select.disabled = disabled  # browsing stays available
        tag("entry", select)
    if picks.categories:
        # One select holds 25 options: with a full set of categories, "every category" becomes a button.
        every = [("c:", render("browse_all", lang), "")] if len(picks.categories) < PAGE else []
        view.choose_keys(every + [(f"c:{key}", label, "") for key, label in picks.categories], f"c:{spot.category}",
                         render("browse_all", lang), lambda interaction, value: move(interaction, spot._replace(
                             category=value[2:], page=0, entry="", room=0)))
        if not every and spot.category:
            view.add(render("browse_all", lang), partial(move, there=spot._replace(category="", page=0, entry="", room=0)))
    if search:
        tag("search", view.add(render("browse_search", lang), partial(search, there=spot)))
    if spot.words:
        tag("clear", view.add(render("browse_clear", lang), partial(move, there=spot._replace(words="", page=0, room=0))))
    if count > 1:       # a list of pages shows both, each greyed at its end
        tag("previous", view.add(render("sheets_previous", lang), partial(move, there=spot._replace(page=max(page - 1, 0))),
                 disabled=not page))
        tag("next", view.add(render("sheets_next", lang), partial(move, there=spot._replace(page=min(page + 1, count - 1))),
                 disabled=page + 1 >= count))
    return lines, spot


def _list_screen(it, character, spot, frame, picks, notes, title, lang, above=()):
    view = sheets.Controls(it)
    moved = partial(_moved, character=character)
    lines, spot = listing(view, picks, spot, lang, title=title, notes=notes, above=above, after=(frame.full,), move=moved,
                          search=partial(_search, character=character))
    if frame.type_it:
        view.add(render("browse_type", lang), frame.type_it, disabled=bool(frame.full))
    view.add(render(frame.back_label, lang), frame.cancel)
    text = "\n".join(localize(line, lang) for line in lines if line)
    return text, _tag(view, it, character, spot)


def card_actions(view, card, lang, callback, *, blocked=False):
    """Draw the actions this card has, including those it cannot use right now."""
    for kind, name in card.actions:
        greyed = kind in card.greyed or (kind == "take" and blocked)
        view.add(localize(name, lang) or render("browse_take", lang), callback(kind), disabled=greyed,
                 style=discord.ButtonStyle.danger if kind in card.danger else discord.ButtonStyle.secondary)


def _card_screen(it, character, spot, frame, card, reason, title, lang, notes=()):
    lines = [*notes, f"**{title}**", *card.lines, f"⚠️ {reason}" if reason else "", frame.full]
    view = sheets.Controls(it)
    once = []       # this copy's Take, pressed and done: a second press of it is "used", not a second weapon
    def action(kind):
        if _hosted(spot):
            return partial(_take, character=character, spot=spot, kind=kind, card=card, revision=frame.revision,
                           once=once)
        if kind == "take" and card.form:
            key, initial = card.form
            return partial(sheets.edit, character=character, form_key=key, place=spot.place._replace(row=0),
                           expected=frame.revision, initial=initial)
        change = contracts.Change(kind, character, (), "", {"section": spot.place.section, "list": frame.list,
                                                            "entry": spot.entry})
        return partial(sheets.change, change=change, revision=frame.revision, screen=spot.place._replace(row=0))

    card_actions(view, card, lang, action, blocked=bool(frame.full or reason))
    view.add(render("browse_back", lang), partial(show, character=character, spot=spot._replace(entry="")))
    view.add(render(frame.back_label, lang), frame.cancel)
    text = "\n".join(localize(line, lang) for line in lines if line)
    return text, _tag(view, it, character, spot)


async def show(it, character, *, spot):
    """Show the picker at this spot after checking ownership. Opened from a host's screen (a card, perhaps), it
    replaces that screen whole."""
    return await replies.screen(it, *_draw(it, character, spot))


async def _moved(it, there, *, character):
    return await show(it, character, spot=there)


async def open_host(it, character, key):
    """Open the picker from a host's own screen, at the start of its list."""
    return await show(it, character, spot=Spot(key))


def drawn(it, character, key):
    """The picker at the start of a host's list, as (text, view), for a game's own reader of its older controls."""
    return _draw(it, character, Spot(key))


async def _back(it, *, character, key):
    return await HOSTS[key].back(it, character)


async def _type_it(it, *, character, key):
    return await HOSTS[key].type_it(it, character)


async def _take(it, *, character, spot, kind, card, revision, once):
    """A host's Take, or another button of its card. Under the write, the card and the revision are read again:
    when either changed, nothing is written and the picker is drawn again as it is now. Done once, this copy's
    buttons answer "used"."""
    found = HOSTS[spot.place]
    if once:
        return await replies.refuse(it, "used", it.client.db_path)
    try:
        with get_conn(it.client.db_path) as conn, one_tx(conn) as tx:
            lang = replies.language(conn, it)
            viewer = Viewer(str(builds.owner(it.user.id)), character, lang)
            owned = bool(sheets._owned(tx, viewer))
            now = _card(contracts.pick_card(tx, found.list, spot.entry, character, viewer)) if owned else None
            current = owned and now == card and found.revision(tx, character) == revision
            if current:
                result = found.take(tx, viewer, spot.entry, kind, revision)
    except CharacterError as error:     # the game refused: nothing written, its words privately
        return await replies.reply_error(it, error, it.client.db_path)
    if not owned:
        return await replies.private(it, render("action_gone", lang))
    if not current:
        # The card as it is now, or the list saying the entry went.
        text, view = _draw(it, character, spot, above=(render(refusals.key("changed"), lang),))
        return await replies.screen(it, text, view)
    once.append(kind)
    return await found.taken(it, character, result)


class SearchForm(announcer.Modal):
    """The words to find. `found(interaction, spot)` answers the submission with the spot searched."""

    def __init__(self, it, spot, lang, found, *, tag=None):
        super().__init__(title=limits.fit(render("browse_search_title", lang), limits.FORM_TITLE, separators=()), timeout=900)
        self.owner_id, self.channel = builds.owner(it.user.id), it.channel_id
        self.spot, self.found = spot, found
        self.words = self.add_text(limits.fit(render("browse_search_words", lang), limits.FORM_LABEL, separators=()), spot.words or None, required=True,
                                   max_length=100)
        if tag is not None:
            tag(self)

    async def interaction_check(self, interaction):
        return await sheets._allowed(interaction, self.owner_id, self.channel)

    async def on_submit(self, interaction):
        words = " ".join(str(self.words.value or "").split())
        await self.found(interaction, self.spot._replace(words=words, page=0, entry="", room=0))

    async def on_error(self, interaction, error):
        await replies.reply_error(interaction, error, interaction.client.db_path)


async def ask_words(it, spot, found, *, tag=None):
    """Open the search form; `tag(form)` gives it the screen's own ID."""
    lang = replies.language(it.client.db_path, it)
    await it.response.send_modal(SearchForm(it, spot, lang, found, tag=tag))


async def _search(it, there, *, character):
    await ask_words(it, there, partial(_moved, character=character),
                    tag=lambda form: _tag(form, it, character, there))


async def restore(it, custom):
    """A stale picker control reopens the picker where it was. It never takes an entry by itself."""
    lang = replies.language(it.client.db_path, it)
    match = _TAG.fullmatch(custom) if len(custom) <= BARE_LIMIT else None
    if not match:
        return await replies.private(it, render("action_gone", lang))
    channel, character, user, where = map(int, match.groups()[:4])
    if where >= 2 * HOST_CODES:
        where = ""                      # outside both bands: no code of either may alias it
    elif where >= HOST_CODES:
        searched, where = where >= HOST_CODES + 10**4, (where - HOST_CODES) % 10**4
        where = next((key for key, found in HOSTS.items() if found.code == where), "")
    else:
        searched, where = where >= 10**4, where % 10**4
    category, page, entry = (int(match[5]), int(match[6]), int(match[7])) if match[5] else (0, 0, 0)
    modal = it.type is discord.InteractionType.modal_submit
    kind = None if modal else it.data.get("component_type")
    values = it.data.get("values") if kind == 3 else None
    picked = (isinstance(values, list) and len(values) == 1 and isinstance(values[0], str)
              and values[0][:2] in ("c:", "e:") and len(values[0]) <= KEY_LIMIT + 2)
    if ((not modal and (it.type is not discord.InteractionType.component or kind not in (2, 3)
                        or (kind == 3 and not picked)))
            or max(channel, user) >= 2**64 or character >= 2**63 or where == ""):
        return await replies.private(it, render("action_gone", lang))
    if await sheets._allowed(it, user, channel):
        notes = []
        # A held filter and a submitted form need one retry. Only an older post establishes a restart.
        if searched or modal:
            message = getattr(it, "message", None)
            shown = getattr(message, "edited_at", None) or getattr(message, "created_at", None)
            started = getattr(it.client, "started_at", None)
            restarted = shown and started and shown < started
            key = "browse_unapplied" if modal else "browse_lost"
            notes.append(render(key if restarted else "browse_retry", lang))
        if not modal and not picked:
            notes.append(render("action_again", lang))
        text, view = _draw(it, character, restore=(where, category, page, entry, values[0] if picked else None),
                           above=notes)
        return await replies.private(it, text, view)
