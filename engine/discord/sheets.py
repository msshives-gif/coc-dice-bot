"""Sheet screens for commands that use the journal: a page, its sections, the editor and the list.

Who may see a sheet is checked at every press (engine/table/audience.py::sheet_access): its owner reads and edits
it; a GM of the campaign it plays in reads it, read-only; anyone else is refused. A page draws only the controls of
the screens and writers the game declares (engine/game.py::SCREENS), so every control it shows answers after a
restart. Opening a page from a command, by its tabs and after a restart is engine/discord/sheet_open.py.
"""
from __future__ import annotations

import re
from dataclasses import asdict, replace
from functools import partial
from typing import NamedTuple
from weakref import WeakValueDictionary
from zlib import crc32

import discord

from engine import launch
from engine.discord import announcer, replies, screen_tags, sheet_page
from engine.discord.confirm import Ask
from engine.discord.post_views import drop_buttons
from engine.game import PICKERS
from engine.text import limits
from engine.discord.interactions import perform
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import actions, audience, contracts
from engine.table.records import Action, Expect, Need, Outcome, Version, Viewer
from engine.text.i18n import Msg, localize, render
from engine.text.post_text import escape_markdown
from engine.text.preferences import get_language

_BATCH = 18  # buttons a page of the list or the editor, with room for the arrows and View sheet
# The same opt-in gates the incoming ID and the destination returned by restore_screen.
SCREENS = {"list": "sheet_list", "page": "sheet_view", "edit": "sheet_edit", "form": "sheet_edit", "rows": "sheet_view"}
# A tab's own ID names the page it opens, so a press after a restart opens that page ("tab" draws a "page"). A
# GM's read-only page and its tabs also name the campaign it was opened for (the last group).
_TAG = re.compile(r"screen:j(list|page|tab|edit|form|rows):([1-9][0-9]{0,19}):(0|[1-9][0-9]{0,18}):"
                  r"([1-9][0-9]{0,19})\.(0|[1-9][0-9]{0,7})(?:\.(0|[1-9][0-9]{0,18})\.(0|[1-9][0-9]{0,18})"
                  r"|\.([1-9][0-9]{0,18}))?:[0-9a-f]{1,32}")
TAB = "screen:jtab:"


class Place(NamedTuple):
    """Where a section screen is. Keys, not positions: a sheet can gain or lose a page meanwhile."""
    page: str
    section: str
    window: int = 0
    row: int = 0

    @property
    def code(self):
        """Up to four digits that find the same page and section in a restored ID."""
        return crc32(f"{self.page}\n{self.section}".encode()) % 10**4


def _tag(view, it, key, character, index, place=None, campaign=None):
    """A section screen carries its place's code instead of an index, its window and the selected row; a GM's page
    the campaign it was opened for, when it fits."""
    if not 0 <= index < 10**8:
        raise ValueError("Sheet position exceeds the screen hint")
    detail = f"{it.user.id}.{index}"
    if campaign is not None and screen_tags.fits("j" + key, it.channel_id, character, f"{detail}.{campaign}"):
        detail = f"{detail}.{campaign}"
    if place:
        if not (0 <= place.window < 2**63 and 0 <= place.row < 2**63):
            raise ValueError("Section position exceeds the screen hint")
        # The longest IDs give up the selection first, then the window. The section always fits.
        detail = next(text for text in (f"{it.user.id}.{place.code}.{window}.{row}" for window, row in
                                        ((place.window, place.row), (place.window, 0), (0, 0)))
                      if screen_tags.fits("j" + key, it.channel_id, character, text))
    return screen_tags.tag(view, "j" + key, character, detail, ctx=it)


def _access(tx, user, character, campaign=None):
    access = audience.sheet_access(tx, user, character, campaign)
    if campaign is not None and access != audience.Access(audience.VIEW, campaign):
        return None
    return access


def _viewing(tx, it, character, lang=None, *, campaign=None, public=False):
    """The presser as the viewer of a sheet (contracts.Viewing), or None when they may not see it. ``campaign``: the
    one a GM's page was opened for; ``public``: the page is (or goes) on a post in the channel."""
    access = _access(tx, it.user.id, character, campaign) if character is not None else audience.Access(audience.EDIT)
    if access is None:
        return None
    return contracts.Viewing(str(it.user.id), character, lang or replies.language(tx, it),
                             getattr(it, "channel_id", None), getattr(it, "guild_id", None), access.mode,
                             access.campaign, "channel" if public else "private")


def _owned(tx, viewer):
    """The sheet's name, for its owner only (who alone may change it)."""
    access = _access(tx, viewer.user, viewer.character)
    if access is None or access.mode != audience.EDIT:
        return None
    return tx.execute("SELECT name FROM characters WHERE character_id=?", (viewer.character,)).fetchone()


async def _may_see(it, character, campaign=None, *, answer=None, held=False):
    """Whether the presser may see the sheet now. If not, privately: to a GM who had this page, the true reason (the
    campaign ended, their role ended, the character left it); to anyone else "no longer available", the same for a
    sheet that is gone as for one they never had, so nothing tells the two apart (``answer`` sends it: a new
    private message unless the caller's screen says it in place)."""
    with get_conn(it.client.db_path) as tx:
        if _access(tx, it.user.id, character, campaign) is not None:
            return True
        lost = audience.sheet_lost(tx, it.user.id, character, campaign, held=held)
        lang = replies.language(tx, it)
    if lost:
        await replies.refuse(it, lost[0], it.client.db_path, **lost[1])
    else:
        await (answer or replies.private)(it, render("action_gone", lang))
    return False


def _name(tx, viewer, kind, key, lang):
    name = contracts.name_of(tx, kind, key, viewer.character, viewer, "private")
    return localize(name, lang) if name else render("sheets_value", lang)


def _uses(screen):
    return launch.current().uses(screen)


class Controls(announcer.View):
    """A screen's buttons, for the person it was shown to. A public page (a sheet posted in the channel) loses
    them when their time is up."""

    _holders = WeakValueDictionary()

    def __init__(self, it, *, public=False):
        super().__init__(timeout=900)
        self.user = it.user.id
        self.channel = getattr(it, "channel_id", None)
        self.public = public
        self.message = None
        self.card = None   # a page drawn as a card goes with its controls

    async def interaction_check(self, interaction):
        return await _allowed(interaction, self.user, self.channel, public=self.public)

    async def on_error(self, interaction, error, item):
        await replies.reply_error(interaction, error, interaction.client.db_path)

    def on_held(self):
        # Two edits can start on the same view. Retire whoever holds the post when this edit succeeds.
        if self.public:
            previous = self._holders.get(self.message.id)
            self._holders[self.message.id] = self
            if previous is not None and previous is not self:
                previous.stop()

    async def on_timeout(self):
        if self.public and self.message is not None and self._holders.get(self.message.id) is self:
            del self._holders[self.message.id]
            await drop_buttons(self)

    def add(self, title, callback, *, disabled=False, emoji=None, style=discord.ButtonStyle.secondary):
        button = discord.ui.Button(label=title, disabled=disabled, emoji=emoji or None, style=style)
        button.callback = callback
        button.full_title = title
        self.add_item(button)
        # A label is a name, not a list; two different buttons never read the same once fitted.
        titled = [item for item in self.children if hasattr(item, "full_title")]
        for item, text in zip(titled, limits.distinct([item.full_title for item in titled], limits.BUTTON_LABEL,
                                                      separators=())):
            item.label = text

    def choose(self, rows, selected, placeholder, callback):
        """One option per row. The callback receives the chosen row number."""
        # The number tells two rows with the same label apart. A row's line lists its parts with " · " and a
        # list inside a part (the wounds behind a condition) with "; ".
        self.choose_keys([(str(row.id), f"#{row.id} {row.label}", row.brief or row.line) for row in rows],
                         str(selected), placeholder, lambda interaction, value: callback(interaction, int(value)),
                         separators=(*limits.SEPARATORS, "; "))

    def choose_keys(self, options, selected, placeholder, callback, *, separators=limits.SEPARATORS):
        """One option per (value, label, description). The callback receives the chosen value."""
        labels = limits.distinct([label or value for value, label, _ in options], limits.OPTION_TEXT, separators=())
        select = discord.ui.Select(placeholder=limits.fit(placeholder, limits.PLACEHOLDER, separators=()), options=[
            discord.SelectOption(label=text, value=value, default=value == selected,
                                 description=limits.fit(line, limits.OPTION_TEXT, separators=separators) or None)
            for (value, _, line), text in zip(options, labels)])

        async def picked(interaction):
            if len(select.values) != 1:
                return await replies.refuse(interaction, "gone", interaction.client.db_path)
            await callback(interaction, select.values[0])

        select.callback = picked
        self.add_item(select)


async def _allowed(it, user, channel, *, public=False):
    """A screen answers only the person it was shown to, in its channel. On a public page the refusal may say whose
    it is; a private screen's names no one."""
    return await replies.admit(it, audience.ACTOR, audience.About(channel=channel, actor=user, private=not public),
                               channel=True)


def _arrows(view, count, index, key, character, lang, campaign=None):
    if index:
        view.add(render("sheets_previous", lang), partial(show, key=key, character=character, index=index-1,
                                                          campaign=campaign, opener=view.user))
    if index + 1 < count:
        view.add(render("sheets_next", lang), partial(show, key=key, character=character, index=index+1,
                                                      campaign=campaign, opener=view.user))


def _forms(state, *, section=False):
    phase = "draft" if state.next is not None else "ready"
    allowed = ("always", phase, state.next) + (("section",) if section else ())
    return [form for form in contracts.sheet_forms() if form.fields and form.when in allowed
            and (state.forms is None or form.key in state.forms)]


def _editor(tx, it, viewer, index, state, lang):
    windows = limits.pages(_forms(state), _BATCH)
    index = min(index, len(windows) - 1)
    view = Controls(it)
    character = viewer.character
    for form in windows[index]:
        view.add(_name(tx, viewer, "form", form.key, lang),
                 partial(edit, character=character, form_key=form.key, index=index))
    _arrows(view, len(windows), index, "edit", character, lang)
    view.add(render("sheets_view", lang), partial(show, character=character))
    return _tag(view, it, "edit", character, index)


def _place(viewer):
    """Where the viewer reads the page: "channel" for a post everyone sees, else "private"."""
    return getattr(viewer, "place", "private")


def _view_page(tx, viewer, index):
    page = sheet_page.checked(contracts.sheet_view(tx, viewer.character, "", viewer, _place(viewer)))[0]
    index = min(index, max(0, len(page.pages) - 1))
    if index:
        page = sheet_page.checked(contracts.sheet_view(tx, viewer.character, page.pages[index], viewer, _place(viewer)))[0]
    return page, index


def _row_line(row, marker=""):
    return f"{marker}#{row.id} {row.label}" + (f" · {row.line}" if row.line else "")


def _tabs(view, it, page, index, character, campaign=None):
    """One button a page, its own ID naming the page it opens (and a GM's campaign); the page shown is greyed. The
    view pressed stops once its page is replaced (sheet_open.turn)."""
    from engine.discord import sheet_open  # a tab is turned on top of this module
    for number, tab in enumerate(page.tabs):
        here = number == index
        view.add(tab.label, partial(sheet_open.turn, character=character, index=number, campaign=campaign,
                                    pressed=view), disabled=here, emoji=tab.emoji,
                 style=discord.ButtonStyle.primary if here else discord.ButtonStyle.secondary)
        detail = f"{it.user.id}.{number}"
        if campaign is not None and screen_tags.fits("jtab", it.channel_id, character, f"{detail}.{campaign}"):
            detail = f"{detail}.{campaign}"     # without it (an ID too long), a restart cannot name the campaign
        screen_tags.tag_item(view.children[-1], "jtab", character, detail, ctx=it)


def _page(tx, it, viewer, index, lang, public=False):
    """A page and its controls. Only the owner gets the writers, and only those whose screens the game uses; a GM's
    read-only page says so."""
    character = viewer.character
    page, index = _view_page(tx, viewer, index)
    content = sheet_page.checked(page)[1]
    if not any(line.strip() for line in content):
        return render("action_gone", lang), None
    game = launch.current()
    edits = viewer.access == audience.EDIT
    state = contracts.creation_state(tx, character) if game.creation_state else None
    listed = []
    for section in page.sections:
        listed += [f"**{section.title}**", *(map(_row_line, section.rows) if section.rows else (section.empty,))]
    # What creation still needs is the owner's, on their private page only.
    after = [*state.errors, *state.notes] if state and edits and not public else []
    note = "" if edits else render("sheets_read_only", lang)
    view = Controls(it, public=public)
    campaign = viewer.campaign
    if page.tabs:
        _tabs(view, it, page, index, character, campaign)
    else:
        _arrows(view, len(page.pages), index, "page", character, lang, campaign)
    key = page.pages[index] if page.pages else ""
    for section in page.sections:
        view.add(localize(section.title, lang),
                 partial(show, character=character, key="rows", place=Place(key, section.key), campaign=campaign,
                         opener=view.user))
    if edits and state is not None and _uses("sheet_edit") and _forms(state):
        view.add(render("sheets_edit", lang), partial(show, character=character, key="edit"))
    if edits and state is not None and state.next is not None and _uses("confirm") and game.finish_sheet:
        view.add(render("sheets_finish", lang), partial(finish, character=character, index=index))
    if edits and page.collection_actions and _uses("confirm") and (game.delete_sheet or game.forget_sheet):
        view.add(render("sheets_delete", lang), partial(delete, character=character, index=index))
    if edits and page.collection_actions and _uses("sheet_list"):
        view.add(render("sheets_list", lang), collection)
    if sheet_page.is_card(page):
        lines = [localize(line, lang) for line in (*page.lines, *listed, *after)]
        view.card = sheet_page.card(sheet_page.localized(page, lang), lines, public=public)
        return note, _tag(view, it, "page", character, index, campaign=campaign)
    lines = [note, page.title, *(f"{name} · {value}" for name, value in page.fields), *page.lines, *listed,
             page.footer, *after]
    return ("\n".join(localize(line, lang) for line in lines if line),
            _tag(view, it, "page", character, index, campaign=campaign))


def _pages(tx, viewer):
    return sheet_page.checked(contracts.sheet_view(tx, viewer.character, "", viewer, _place(viewer)))[0].pages or ("",)


def _find(tx, viewer, code, window, row):
    """The place a restored ID names, wherever its page is now. An ambiguous code finds nothing."""
    found = []
    for index, key in enumerate(_pages(tx, viewer)):
        for section in _view_page(tx, viewer, index)[0].sections:
            place = Place(key, section.key, window, row)
            if place.code == code:
                found.append(place)
    return found[0] if len(found) == 1 else None


def _rows(tx, it, viewer, place, lang):
    """One section of a page: its rows, a select, Add, and Edit, Remove and actions for the selection. Only the
    owner gets the forms, the picker and the changes, and only where the game uses their screens."""
    character = viewer.character
    game = launch.current()
    forms = viewer.access == audience.EDIT and _uses("sheet_edit")
    writes = viewer.access == audience.EDIT and bool(game.make_change) and _uses("confirm")
    # Read before the rows: a write in between makes the screen stale, never current.
    revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (character,)).fetchone()
    pages = _pages(tx, viewer)
    page = _view_page(tx, viewer, pages.index(place.page))[0] if place.page in pages else None
    section = next((s for s in page.sections if s.key == place.section), None) if page else None
    if section is None:
        return render("action_gone", lang), None
    rows = section.rows
    selected = next((row for row in rows if row.id == place.row), None)
    windows = limits.pages(rows, limits.OPTIONS)
    count = len(windows)
    window = limits.page_of(windows, selected) if selected else min(place.window, count - 1)
    shown = windows[window]
    here = place._replace(window=window, row=selected.id if selected else 0)
    move = partial(show, character=character, key="rows", campaign=viewer.campaign, opener=it.user.id)
    lines = [page.title, f"**{section.title}**"]
    for row in shown:
        lines += (_row_line(row, "▸ "), *row.detail) if row is selected else (_row_line(row),)
    lines += [] if shown else [section.empty]
    lines.append(f"{window+1}/{count}" if count > 1 else "")
    lines.append(section.full)
    lines.insert(0, "" if viewer.access == audience.EDIT else render("sheets_read_only", lang))
    view = Controls(it)
    if shown:
        view.choose(shown, here.row, localize(section.title, lang),
                    lambda interaction, row: move(interaction, place=here._replace(row=row)))
    if forms and section.form and section.add:
        view.add(localize(section.add, lang), partial(edit, character=character, form_key=section.form,
                                                      place=here._replace(row=0)), disabled=bool(section.full))
    if viewer.access == audience.EDIT and section.pick and any(map(_uses, PICKERS)):
        from engine.discord import picker  # the picker is drawn on top of this module
        view.add(localize(section.pick_label, lang) or render("sheets_pick", lang),
                 partial(picker.show, character=character, spot=picker.Spot(here._replace(window=0, row=0))),
                 disabled=bool(section.full))
    for target, title in section.buttons:
        greyed = target in section.greyed   # shown, not pressable now; a press that still arrives reaches the game
        if target.startswith("form:"):
            if forms:
                view.add(localize(title, lang), partial(edit, character=character, form_key=target[5:],
                                                        place=here._replace(row=0)), disabled=greyed)
        elif writes:
            act = contracts.Change(target, character, (), "", {"section": section.key})
            view.add(localize(title, lang), partial(change, change=act, revision=revision, screen=here),
                     disabled=greyed)
    if selected and forms:
        if section.form:
            view.add(render("sheets_edit", lang), partial(edit, character=character, form_key=section.form,
                                                          row=selected.id, place=here))
        for form_key, title in section.edits:
            view.add(localize(title, lang), partial(edit, character=character, form_key=form_key,
                                                    row=selected.id, place=here))
    if selected and writes:
        for kind, title in (("remove", section.remove),) * bool(section.remove) + selected.actions:
            act = contracts.Change(kind, character, (), "", {"section": section.key, "row": selected.id})
            # The number may name something else by now, so the write holds only for what was shown.
            view.add(localize(title, lang), partial(change, change=act, revision=revision, screen=here),
                     disabled=kind in selected.greyed)
    if window:
        view.add(render("sheets_previous", lang), partial(move, place=here._replace(window=window-1, row=0)))
    if window + 1 < count:
        view.add(render("sheets_next", lang), partial(move, place=here._replace(window=window+1, row=0)))
    view.add(render("sheets_view", lang), partial(show, character=character, place=here, campaign=viewer.campaign,
                                                  opener=view.user))
    text = "\n".join(localize(line, lang) for line in lines if line)
    return text, _tag(view, it, "rows", character, 0, here)


def _draw(it, character=None, key="page", index=0, *, place=None, restore=None, public=False, campaign=None, listing=None):
    """A place names its page by key. To restore a section, pass its (code, window, row). ``public``: the page is
    (or goes) on a post in the channel, which only its owner's page may be; ``campaign``: the one a GM's page was
    opened for. What the presser may do with the sheet is read again here."""
    with get_conn(it.client.db_path) as tx:
        lang = replies.language(tx, it)
        gone = render("action_gone", lang), None
        viewer = _viewing(tx, it, character, lang, campaign=campaign, public=public)
        if viewer is None or viewer.access != audience.EDIT and (key in ("edit", "form") or public):
            return gone
        if restore and key == "rows":
            place = _find(tx, viewer, *restore)
            if place is None:
                return gone
        if place:
            pages = _pages(tx, viewer)
            index = pages.index(place.page) if place.page in pages else 0
        if restore:
            # The game gates the page. The section, window and row are the screen's own navigation.
            screen = contracts.restore_screen(tx, key, str(index), viewer, _place(viewer))
            if screen is None:
                return gone
            key = screen.key
            index = screen.state.get("index", index)
        if (key not in SCREENS or not _uses(SCREENS[key]) or not isinstance(index, int) or not 0 <= index < 10**8
                or public and key != "page"
                or viewer.access != audience.EDIT and key not in ("page", "rows")):
            return gone
        if key == "list":
            if character is not None:
                return gone
            from engine.discord import sheet_list  # the list uses Controls and opens sheets
            return sheet_list.draw(tx, it, viewer, index, listing)
        if character is None:
            return gone
        if key in ("edit", "form"):
            state = contracts.creation_state(tx, character)
            return render("sheets_edit", lang), _editor(tx, it, viewer, index, state, lang)
        if key == "rows":
            return _rows(tx, it, viewer, place, lang) if place else gone
        return _page(tx, it, viewer, index, lang, public)


async def show(it, character, *, key="page", index=0, place=None, campaign=None, opener=None):
    """Show the selected sheet page, section or editor, to someone who may see the sheet (a GM: for ``campaign``)."""
    if character is not None and not await _may_see(it, character, campaign, held=opener == it.user.id,
                                                    answer=lambda it, text: replies.screen(it, text)):
        return None
    return await replies.screen(it, *_draw(it, character, key, index, place=place, campaign=campaign))


async def collection(it, *, category=""):
    """List the presser's sheets, optionally starting on one category."""
    return await replies.screen(it, *_draw(it, key="list", listing={"category": category}))


def _redraw_rows(it, result, *, character, screen=None, restore=None):
    """After a section write, return to the section. A game's "row:<n>" target selects that row."""
    if "list" in result.redraw:
        return redraw(it, result, character=character, removed=True)
    row = next((int(t[4:]) for t in result.redraw
                if t.startswith("row:") and t[4:].isdecimal() and t[4:].isascii() and int(t[4:]) < 2**63), None)
    if restore:
        return _draw(it, character, "rows", restore=(*restore[:2], restore[2] if row is None else row))
    return _draw(it, character, "rows", place=screen if row is None else screen._replace(row=row))


def redraw(it, result, *, character=None, removed=False):
    """Prefer explicit sheet destinations. The receipt also identifies a new sheet."""
    targets = result.redraw or (("list",) if removed else ())
    if not targets:
        return _draw(it, result.made.character or character)
    lines, view = [], None
    # Only to a screen the game uses: otherwise the receipt alone answers.
    usable = {"list": "sheet_list", "sheet": "sheet_view", "edit": "sheet_edit"}
    for target in targets:
        key, _, number = target.partition(":")
        if key not in usable or not _uses(usable[key]):
            continue
        if key == "list":
            text, view = _draw(it, key="list")
        elif number.isdecimal():
            text, view = _draw(it, int(number), "page" if key == "sheet" else key)
        else:
            continue
        lines.append(text)
    return "\n".join(lines), view


async def start(it, name, variant, *, limit, data=None, confirm=None, asked=None):
    """Create a sheet with the command's collection limit and open it. ``data``: the new record's first values, for
    the game's start_sheet to read from the action's data["values"] (a record its command makes whole). A question the
    game asks first is stored like every other, so its Confirm still answers after a restart."""
    action = Action("start", data=dict(name=name, variant=variant, limit=limit, **({"values": data} if data else {})))
    write = partial(contracts.start_sheet, name=name, variant=variant, limit=limit)
    ask = _ask(it, {"do": "start", "character": None, "name": name, "variant": variant, "limit": limit,
                    **({"data": data} if data else {})}, asked=asked)
    return await perform(it, action, write, redraw=redraw, confirm=confirm, ask=ask,
                         preview=lambda ctx: actions.preview_input(ctx, write, Expect()))


async def copy(it, character, name, *, limit, confirm=None, asked=None):
    """Give the copy a new name and open its own page; a question first is stored, as for start."""
    action = Action("copy", character, data=dict(name=name, limit=limit))
    write = partial(contracts.copy_sheet, name=name, limit=limit)
    ask = _ask(it, {"do": "copy", "character": character, "name": name, "limit": limit}, asked=asked)
    return await perform(it, action, write, redraw=redraw, confirm=confirm, ask=ask,
                         preview=lambda ctx: actions.preview_input(ctx, write, Expect()))


def _finish_terms(context):
    state = contracts.creation_state(context.tx, context.request.action.character)
    return (Expect(), state.need) if state.need else None


def _ask(it, terms, *, danger=False, asked=None):
    """A sheet screen's question. Asked from a private page or section, it replaces that screen, and Cancel puts it
    back. Asked again after a restart, it keeps where it was first shown."""
    if asked is not None:
        in_place = asked.in_place
    else:
        in_place = any(terms.get(k) is not None for k in ("page", "screen", "listing")) and replies.on_private_screen(it)
    data = (terms.get("change") or {}).get("data")
    section = data.get("section") if isinstance(data, dict) else None
    return Ask("sheet", terms, danger=danger, in_place=in_place, what=f"{terms['do']}:{section or ''}")


async def finish(it, character, *, confirm=None, index=None, asked=None):
    """The game rechecks completion, including any reasons to ask first."""
    return await perform(it, Action("finish", character), contracts.finish_sheet, confirm=confirm,
                         preview=_finish_terms, redraw=partial(redraw, character=character),
                         ask=_ask(it, {"do": "finish", "character": character, "page": index}, asked=asked))


def _delete_terms(tx, character, actor):
    name, = _owned(tx, Viewer(actor, character))
    prompt = Msg("sheets_delete_ask", name=escape_markdown(name), id=character)
    return Need(("delete",), prompt, {"name": name})


def _delete(call, *, it):
    if launch.current().delete_sheet:
        return contracts.delete_sheet(call)
    if launch.current().sheet_entries:
        from engine.discord import sheet_list
        lang = get_language(call.tx, call.actor, getattr(it, "locale", None))
        if not sheet_list.allows_delete(call.tx, _viewing(call.tx, it, None, lang), call.character):
            return Outcome("refused", why="unavailable")
    if call.confirmed is None:
        return Outcome("needs", need=_delete_terms(call.tx, call.character, call.actor))
    return contracts.forget_sheet(call)


async def delete(it, character, *, confirm=None, index=None, asked=None, listing=None):
    """Only a confirmed request can reach the cleanup contract."""
    write = partial(_delete, it=it)

    def terms(context):
        return actions.preview_input(context, write, Expect())

    data = {"do": "delete", "character": character, "page": index}
    if listing is not None:
        data["listing"] = listing
    return await perform(it, Action("delete", character), write, confirm=confirm, preview=terms,
                         redraw=partial(redraw, removed=True),
                         ask=_ask(it, data, danger=True, asked=asked))


def _expect(character, revision):
    return Expect((Version("sheet", character, revision),))


def register_change(bot, kind):
    """Register a command's input-free sheet change for restart recovery."""
    if kind in ("edit", "start", "copy", "delete", "finish", "start_test", "answer", "answer_p"):
        raise ValueError("Reserved sheet action")
    bot.sheet_changes.add(kind)


async def change(it, change, *, revision=None, confirm=None, screen=None, command=False, asked=None):
    """Submit all typed fields together. A blank remains a blank for the game.

    A change made from a section names its place and returns to it. With a revision, nothing is
    written unless the sheet is still the one the screen showed.
    Whether the table sees a change is the game's: whatever its History tells the channel is posted
    there, the same for a command and for a button on a screen. A command's post is its whole answer;
    a screen's presser also gets the screen back.
    """
    write = partial(contracts.make_change, change=change)
    character = change.target
    if change.kind in ("finish", "delete", "start", "copy"):
        raise ValueError("Reserved sheet action")
    if change.kind in it.client.sheet_changes and (change.fields or change.data or change.reason or revision is not None):
        raise ValueError("A registered change takes only a character")
    expect = Expect() if revision is None else _expect(character, revision)

    def terms(context):
        current = Expect() if revision is None else _expect(character, context.sheet.revision)
        return actions.preview_input(context, write, current)

    again = (None if command else partial(_redraw_rows, character=character, screen=screen) if screen
             else partial(redraw, character=character))
    saved = dict(asdict(change), character=change.target)
    del saved["target"]
    ask = _ask(it, {"do": "change", "character": character, "change": saved, "revision": revision,
                    "screen": screen._asdict() if screen else None, "command": command},
               danger=change.kind == "remove", asked=asked)
    return await perform(it, change.action(), write, expect=expect, preview=terms, confirm=confirm, redraw=again,
                         announce=True, ask=ask)



class _RowGone(LookupError):
    pass


class SheetForm(announcer.Modal):
    LABELS = True

    def __init__(self, tx, it, viewer, form, index, lang, *, row=None, place=None):
        super().__init__(title=limits.fit(_name(tx, viewer, "form", form.key, lang), limits.FORM_TITLE, separators=()),
                         timeout=900)
        self.owner_id, self.channel = it.user.id, it.channel_id
        self.character = viewer.character
        self.form_key = form.key
        self.screen = place
        keys = tuple(field.key for field in form.fields)
        values = contracts.read_values(tx, self.character, keys, viewer, "private", "edit")
        self.revision = values.revision
        by_row = {(v.key, v.row): v for v in values.items}
        definitions = {item.key: item for item in contracts.value_list()}
        self.inputs = []
        for field in form.fields:
            if row is not None and field.row is None:
                field = replace(field, row=row)  # a section's Edit binds every field to the selected row
                if (field.key, row) not in by_row:
                    raise _RowGone(row)
            value = by_row[field.key, field.row]
            title = _name(tx, viewer, "value", field.key, lang)
            entry = definitions[field.key].entry
            if entry == "signed":
                current = value.now if value.now is not None else "—"
                hint = render("sheets_signed", lang, value=current)
                control = self.add_text(limits.fit(title, limits.FORM_LABEL, separators=()), max_length=limits.TEXT_INPUT,
                                        placeholder=limits.fit(hint, limits.FORM_HINT, separators=()))
            else:
                hint = field.what_blank_does or (value.blank.text if value.blank else "")
                control = self.add_text(limits.fit(title, limits.FORM_LABEL, separators=()), value.stored,
                                        max_length=limits.TEXT_INPUT,
                                        description=limits.fit(localize(hint, lang), limits.FORM_HINT, separators=()) or None)
            self.inputs.append((field, entry, control))
        _tag(self, it, "rows" if place else "form", self.character, index, place)

    async def on_submit(self, interaction):
        if not await _allowed(interaction, self.owner_id, self.channel):
            return
        fields = []
        for field, entry, control in self.inputs:
            raw = control.value
            if raw == (control.default or ""):
                continue
            op = "set" if raw else "clear"
            if entry == "signed" and len(raw) > 1:
                if raw.startswith("="):
                    raw = raw[1:]
                elif raw.startswith(("+", "-")):
                    op, raw = ("add" if raw[0] == "+" else "subtract"), raw[1:]
            fields.append(contracts.Edit(field.key, op, raw, field.row))
        if not fields:
            if self.screen:
                return await show(interaction, self.character, key="rows", place=self.screen)
            return await show(interaction, self.character)
        edits = contracts.Change("edit", self.character, tuple(fields), "", {"form": self.form_key})
        return await change(interaction, edits, revision=self.revision, screen=self.screen)

    async def on_error(self, interaction, error):
        await replies.reply_error(interaction, error, interaction.client.db_path)


async def edit(it, character, form_key, *, index=0, row=None, place=None):
    """Open an available form with the stored values of its exact rows, or of the chosen section row."""
    viewer = Viewer(str(it.user.id), character)
    modal = gone = None
    with get_conn(it.client.db_path) as conn, one_tx(conn) as tx:
        lang = replies.language(conn, it)
        if _owned(tx, viewer):
            for form in _forms(contracts.creation_state(tx, character), section=place is not None):
                if form.key == form_key:
                    try:
                        modal = SheetForm(tx, it, viewer, form, index, lang, row=row, place=place)
                    except _RowGone:
                        gone = render("action_gone", lang)
                    break
    if gone:
        text, view = _draw(it, character, "rows", place=place._replace(row=0))
        return await replies.private(it, gone + "\n" + text, view)
    if modal is None:
        return await replies.private(it, render("action_gone", lang))
    return await it.response.send_modal(modal)
