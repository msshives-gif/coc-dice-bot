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
from inspect import signature
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import NamedTuple
from zlib import crc32

import discord

from engine.storage import builds
from engine.config import GAME
from engine.discord.registry import PerGame
from engine.errors import CharacterError
from engine.discord import announcer, controls, delivery, pick_layout, replies, screen_tags, sheets, tick_menu
from engine.text import limits, refusals
from engine.storage.connection import get_conn
from engine.storage.generation import BARE_LIMIT
from engine.storage.one_tx import one_tx
from engine.table import contracts, ticks
from engine.table.records import Viewer
from engine.text.i18n import localize, render
from engine.discord.pick_controls import arrows, categories, embedded, menu, page_menu, window
from engine.discord.pick_layout import Layout, _listed, _marked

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
    `full(tx, viewer)`, the reason Type it is unavailable, or an empty string. With `many`, the list's entries are
    ticked several at a time (its pick_list returns Picks.many) and Save writes them together: `take(tx, viewer,
    keys, "choose", revision)` with the tuple of ticked keys in order, perhaps empty. Multi-pick Type it gets
    a third argument, resume(interaction, added=()), to restore this edition on form return. Stage any
    new keys in the offer without writing or advancing revision. The same checks as a menu press apply."""
    key: str
    list: str  # the list key pick_list and pick_card read
    revision: Callable
    take: Callable
    taken: Callable
    back: Callable
    type_it: Callable | None = None
    back_label: str = ""
    full: Callable | None = None
    many: bool = False

    @property
    def code(self):
        return crc32(f"host\n{self.key}".encode()) % 10**4


HOSTS: dict[str, Host] = {}
_game_hosts = PerGame(dict)


def hosts() -> dict[str, Host]:
    return _game_hosts.get(HOSTS)


def _same(one, other):
    """Only plain module functions can be equivalent after re-import. Other callbacks carry instance state."""
    return (one.key, one.list, one.back_label, one.many) == (other.key, other.list, other.back_label, other.many) and all(
        controls.same_callback(getattr(one, part), getattr(other, part)) for part in ("revision", "take", "taken", "back", "type_it", "full"))


def host(found: Host) -> Host:
    """Register a game's screen that opens the picker. Two hosts with one code would find nothing after a restart,
    and a second, different host under a key already taken would take its IDs over: either stops the import."""
    registered = hosts()
    if found.many and found.type_it:
        try:
            signature(found.type_it).bind(None, None, None)
        except TypeError as exc:
            raise ValueError("Multi-pick Host.type_it requires (interaction, character, resume)") from exc
    clash = next((other.key for other in registered.values() if other.code == found.code and other.key != found.key), None)
    if not found.key or clash is not None:
        raise ValueError(f"Picker host {found.key!r} would share its code with {clash!r}")
    if found.key in registered and not _same(registered[found.key], found):
        raise ValueError(f"Picker host {found.key!r} is registered already")
    registered[found.key] = found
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


@dataclass(frozen=True)
class FromStep:
    """Keep a return separate from list pages and search. Dead controls restore the originating step."""
    key: str
    link: object

    def __post_init__(self):
        host = hosts().get(self.key)
        if not host:
            raise ValueError(f"Unknown Control.picker host {self.key!r}")
        try:
            signature(host.taken).bind(None, None, None, link=self.link)
            if host.type_it and not host.many:
                signature(host.type_it).bind(None, None, link=self.link)
        except TypeError as exc:
            raise ValueError("Control.picker needs Host.taken and single Type it to accept link=") from exc


def _hosted(spot):
    return isinstance(spot.place, (str, FromStep))


def _host(spot):
    return hosts()[spot.place.key if isinstance(spot.place, FromStep) else spot.place]


def _returning(spot):
    return dict(link=spot.place.link) if isinstance(spot.place, FromStep) else {}


def _tag(view, it, character, spot, dirty=False):
    """The longest IDs give up the entry, then the page and category. What opened the picker, and whether a search
    was typed, always fit. A marked suffix records unsaved ticks even on the shortest form."""
    if isinstance(spot.place, FromStep):
        return spot.place.link.tag(view, it, dirty=dirty, searched=bool(spot.words))
    cat, entry = code(spot.category, 10**4), code(spot.entry, 10**8)
    page = spot.page if spot.page < 10**4 else 0
    where = HOST_CODES + hosts()[spot.place].code if _hosted(spot) else spot.place.code
    head = f"{builds.owner(it.user.id)}.{where + 10**4 * bool(spot.words)}"
    detail = next(text for text in (f"{head}.{cat}.{page}.{entry}", f"{head}.{cat}.{page}.0", head)
                  if screen_tags.fits("jpick", it.channel_id, character, text))
    return screen_tags.tag(view, "jpick", character, detail, ctx=it, marker="d" if dirty else "")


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
    if isinstance(place, FromStep):
        frame = _frame(tx, viewer, place.key)
        async def typed(it):
            await hosts()[place.key].type_it(it, character, link=place.link)
        return frame._replace(cancel=place.link.back, type_it=typed if frame.type_it else None, back_label="history_back")
    if isinstance(place, str):
        found = hosts().get(place)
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


def _restored_place(tx, viewer, where):
    """What a restored ID's code names: a host's key, a section's place, or None."""
    if isinstance(where, str):
        return where if where in hosts() else None
    if not GAME.uses("pick_screens"):
        return None
    return sheets._find(tx, viewer, where, 0, 0)


def _draw(it, character, spot=None, *, restore=None, above=(), draft=None, change=None, lost=False):
    """Draw the list, or the chosen entry's card, with the lines `above` it. To restore, pass (host key or section
    code, category, page, entry, value) codes. A list ticked several at a time starts from its revision-bound draft or from the
    game's checked defaults."""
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
        many = _hosted(spot) and _host(spot).many
        if many != (picks.many is not None):
            raise TypeError("A list ticked several at a time (Picks.many) opens from a Host with many, and only there")
        if restore:
            category = _found(restore[1], names, 10**4)
            entry = "" if many else _found(restore[3], (e.key for e in picks.entries), 10**8)
            value = restore[4] or ""
            if value.startswith("c:"):
                category, entry = (value[2:] if value[2:] in names else ""), ""
                spot = spot._replace(page=0)
            elif value.startswith("e:"):
                entry = value[2:]
            spot = spot._replace(category=category, entry=entry)
        if many:
            spot = spot._replace(entry="")
            if draft and draft.revision != frame.revision:
                spot = Spot(spot.place)
            if lost:
                notes.append(render("ticks_lost", lang))
            draft, dirty = tick_menu.read(picks, frame.revision, draft, change, lang, notes)
        card = None
        if spot.entry:
            card = _card(contracts.pick_card(tx, frame.list, spot.entry, character, viewer))
            if card is None:
                notes.append(render("browse_gone", lang))
                if picks.hidden_note and any(e.key == spot.entry for e in picks.hidden):
                    notes.append(picks.hidden_note)     # the game's reason it is not on the list now
                spot = spot._replace(entry="")
        if card is None and _hosted(spot) and (full := _host(spot).full):
            frame = frame._replace(full=full(tx, viewer))
    title = localize(picks.title or frame.title, lang)
    if card is not None:
        reason = next((e.disabled for e in picks.entries if e.key == spot.entry), "")
        return _card_screen(it, character, spot, frame, card, reason, title, lang, above)
    if many:
        return _many_screen(it, character, spot, frame, picks, draft, dirty, notes, title, lang, above)
    return _list_screen(it, character, spot, frame, picks, notes, title, lang, above)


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


async def _redraw(it, character, spot, draft, change=None, warning=""):
    """Hand off a claimed draft only when the replacement went through."""
    sent = None
    try:
        async with replies.host_lock(it):
            text, view = _draw(it, character, spot, draft=draft, change=change)
            if warning and warning not in text:
                text = warning + "\n" + text
            sent = await replies.screen(it, text, view)
            return sent
    finally:
        if sent is None:
            draft.claimed = False


def _many_screen(it, character, spot, frame, picks, draft, dirty, notes, title, lang, above=()):
    """Every callback on this message and its forms shares one claim until the next edition arrives."""
    view = sheets.Controls(it)

    async def move(interaction, there, change=None):
        if not draft.claim():
            return await draft.old(interaction)
        await _redraw(interaction, character, there, draft, change)

    async def tick(interaction, change):
        await move(interaction, spot, change)

    async def search(interaction, there):
        if draft.claimed:
            return await draft.old(interaction)
        await ask_words(interaction, there, move, tag=lambda form: _tag(form, interaction, character, there, dirty))

    async def typed(interaction):
        if draft.claimed:
            return await draft.old(interaction)
        async def resume(it, added=()):
            await move(it, spot, tick_menu.addition(added))

        await _host(spot).type_it(interaction, character, resume)

    async def cancel(interaction):
        if not draft.claim():
            return await draft.old(interaction)
        # Host callbacks can send a screen without returning its receipt.
        delivered = False
        try:
            await frame.cancel(interaction)
            delivered = delivery.seen(interaction)
        finally:
            if not delivered:
                draft.claimed = False

    lines, spot = listing(view, picks, spot, lang, title=title, after=(frame.full,), move=move, search=search,
                          ticked=draft.keys, tick=tick, transition=True)
    view.add(localize(picks.many.action, lang) or render("ticks_save", lang),
             partial(_save, character=character, spot=spot, draft=draft),
             disabled=bool(ticks.short(picks.many, draft.keys)))
    if frame.type_it:
        view.add(render("browse_type", lang), typed, disabled=bool(frame.full))
    view.add(render(frame.back_label, lang), cancel)
    text = "\n".join(localize(line, lang) for line in (*above, *notes, *lines) if line)
    return text, _tag(view, it, character, spot, dirty)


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
    replaces that screen whole. A fresh list starts with the saved choice."""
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
    return await hosts()[key].back(it, character)


async def _type_it(it, *, character, key):
    return await hosts()[key].type_it(it, character)


async def _take(it, *, character, spot, kind, card, revision, once):
    """A host's Take, or another button of its card. Under the write, the card and the revision are read again:
    when either changed, nothing is written and the picker is drawn again as it is now. Done once, this copy's
    buttons answer "used"."""
    found = _host(spot)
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
    return await found.taken(it, character, result, **_returning(spot))


async def _save(it, *, character, spot, draft):
    """A host's Save of the ticks. Under the write the list and the revision are read again: when the revision
    changed, a ticked entry left the list or the ticks no longer fit the bounds, nothing is written and the ticks
    are drawn again on the list as it is now. Saved once, this copy's Save answers "used"."""
    if not draft.claim():
        return await draft.old(it)
    found = _host(spot)
    ticked, revision = draft.keys, draft.revision
    try:
        with get_conn(it.client.db_path) as conn, one_tx(conn) as tx:
            lang = replies.language(conn, it)
            viewer = Viewer(str(builds.owner(it.user.id)), character, lang)
            owned = bool(sheets._owned(tx, viewer))
            picks = _checked(contracts.pick_list(tx, found.list, character, viewer)) if owned else None
            current = (owned and picks.many is not None and not tick_menu.offered(picks, ticked)[1]
                       and not ticks.short(picks.many, ticked) and found.revision(tx, character) == revision)
            if current:
                result = found.take(tx, viewer, ticked, "choose", revision)
    except CharacterError as error:     # the game refused: nothing written, its words privately
        draft.claimed = False
        return await replies.reply_error(it, error, it.client.db_path)
    except Exception:
        draft.claimed = False
        raise
    if not owned:
        return await replies.private(it, render("action_gone", lang))
    if not current:
        return await _redraw(it, character, spot, draft, warning=render(refusals.key("changed"), lang))
    draft.saved = True
    return await found.taken(it, character, result, **_returning(spot))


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
        where = next((key for key, found in hosts().items() if found.code == where), "")
    else:
        searched, where = where >= 10**4, where % 10**4
    category, page, entry = (int(match[5]), int(match[6]), int(match[7])) if match[5] else (0, 0, 0)
    modal = it.type is discord.InteractionType.modal_submit
    kind = None if modal else it.data.get("component_type")
    values = it.data.get("values") if kind == 3 else None
    picked = (isinstance(values, list) and len(values) == 1 and isinstance(values[0], str)
              and values[0][:2] in ("c:", "e:") and len(values[0]) <= KEY_LIMIT + 2)
    # A list ticked several at a time: its menu's ticks are never applied after a restart; a category still is.
    many = where in hosts() and hosts()[where].many
    ticks_pressed = many and isinstance(values, list) and len(values) <= PAGE and all(
        isinstance(v, str) and v.startswith("e:") and len(v) <= KEY_LIMIT + 2 for v in values)
    picked = picked and not (many and values[0].startswith("e:"))
    if ((not modal and (it.type is not discord.InteractionType.component or kind not in (2, 3)
                        or (kind == 3 and not (picked or ticks_pressed))))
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
                           above=notes, lost=many and screen_tags.marked(custom, "d"))
        return await replies.private(it, text, view)
