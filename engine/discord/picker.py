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
from dataclasses import dataclass
from functools import partial
from typing import NamedTuple

import discord

from engine.storage import builds
from engine.config import GAME
from engine.discord.registry import PerGame
from engine.errors import CharacterError
from engine.discord import announcer, controls, delivery, form_drafts, replies, screen_tags, sheets, sheet_viewer, tick_menu
from engine.text import limits, refusals
from engine.storage.connection import get_conn
from engine.storage.generation import BARE_LIMIT
from engine.storage.one_tx import one_tx
from engine.table import contracts, ticks
from engine.table.records import Viewer
from engine.text.i18n import localize, render
from engine.discord.pick_listing import PAGE, KEY_LIMIT, code, _checked, _card, _found, listing, card_actions
from engine.discord.pick_sources import Host, _Frame

_TAG = re.compile(r"screen:jpick:([1-9][0-9]{0,19}):([1-9][0-9]{0,18}):([1-9][0-9]{0,19})\.([0-9]{1,5})"
                  r"(?:\.([0-9]{1,4})\.(0|[1-9][0-9]{0,3})\.([0-9]{1,8}))?:[0-9a-f]{1,32}")
# What opened the picker, in its ID: a section's code below this, a host's code plus this from here on, up to
# twice this. Either gains 10000 while a search is held.
HOST_CODES = 2 * 10**4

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


def _section(tx, viewer, place):
    pages = sheet_viewer._pages(tx, viewer)
    if place.page not in pages:
        return None
    page = sheet_viewer._view_page(tx, viewer, pages.index(place.page))[0]
    return next((s for s in page.sections if s.key == place.section and s.pick), None)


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
                      type_it=partial(_type_it, character=character, key=place) if found.type_it and sheet_viewer._uses("sheet_edit") else None,
                      cancel=partial(_back, character=character, key=place),
                      back_label=found.back_label or "action_cancel")
    section = _section(tx, viewer, place)
    if section is None:
        return None
    revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (character,)).fetchone()
    type_it = (partial(sheets.edit, character=character, form_key=section.form, place=place._replace(row=0))
               if section.form and section.add and sheet_viewer._uses("sheet_edit") else None)
    return _Frame(section.pick, revision, section.title, section.full, type_it,
                  partial(sheets.show, character=character, key="rows", place=place))


def _restored_place(tx, viewer, where):
    """What a restored ID's code names: a host's key, a section's place, or None."""
    if isinstance(where, str):
        return where if where in hosts() else None
    if not GAME.uses("pick_screens"):
        return None
    return sheet_viewer._find(tx, viewer, where, 0, 0)


def _draw(it, character, spot=None, *, restore=None, above=(), draft=None, change=None, lost=False):
    """Draw the list, or the chosen entry's card, with the lines `above` it. To restore, pass (host key or section
    code, category, page, entry, value) codes. A list ticked several at a time starts from its revision-bound draft or from the
    game's checked defaults."""
    notes = []
    with get_conn(it.client.db_path) as tx:
        lang = replies.language(tx, it)
        viewer = Viewer(str(builds.owner(it.user.id)), character, lang)
        gone = render("action_gone", lang), None
        if not sheet_viewer._owned(tx, viewer):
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


def _card_screen(it, character, spot, frame, card, reason, title, lang, notes=()):
    lines = [*notes, f"**{title}**", card.notice, *card.lines, f"⚠️ {reason}" if reason else "", frame.full]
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
            owned = bool(sheet_viewer._owned(tx, viewer))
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
            owned = bool(sheet_viewer._owned(tx, viewer))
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
            self.words.custom_id = "again:search"
            tag(self)

    async def interaction_check(self, interaction):
        return await sheet_viewer.allowed(interaction, self.owner_id, self.channel)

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
    if await sheet_viewer.allowed(it, user, channel):
        notes = []
        if searched or modal:
            key = "browse_unapplied" if modal else "browse_lost"
            notes.append(render(key, lang))
        if not notes and not picked:
            notes.append(render("old_retry", lang))
        text, view = _draw(it, character, restore=(where, category, page, entry, values[0] if picked else None),
                           above=notes, lost=many and screen_tags.marked(custom, "d"))
        if modal and (GAME.sheet_editor or form_drafts.incoming(it)):
            button = next((b for b in getattr(view, "children", ())
                           if getattr(b, "label", "") == render("browse_search", lang)), None)
            return await form_drafts.give_back(it, form_drafts.incoming(it),
                                               header=form_drafts.direction(lang, button), view=view,
                                               screen=text.removeprefix(notes[0]).lstrip(), lang=lang,
                                               recovery=True, reopen=False)
        return await replies.private(it, text, view)
