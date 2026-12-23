"""Private sheet controls for commands that use the journal."""
from __future__ import annotations

import re
from dataclasses import asdict, replace
from functools import partial
from typing import NamedTuple
from zlib import crc32

import discord

from engine.discord import announcer, replies, screen_tags
from engine.discord.confirm import Ask, asks
from engine.text import limits
from engine.discord.interactions import perform, present
from engine.storage.connection import get_conn
from engine.storage.generation import BARE_LIMIT
from engine.storage.one_tx import one_tx
from engine.table import actions, audience, contracts, prompts
from engine.table.records import Action, Expect, Need, Outcome, Version, Viewer
from engine.text.i18n import Msg, localize, render
from engine.text.post_text import escape_markdown

_BATCH = 18  # buttons a page of the list or the editor, with room for the arrows and View sheet
SCREENS = ("list", "page", "edit", "form", "rows")
_TAG = re.compile(r"screen:j(list|page|edit|form|rows):([1-9][0-9]{0,19}):(0|[1-9][0-9]{0,18}):"
                  r"([1-9][0-9]{0,19})\.(0|[1-9][0-9]{0,7})(?:\.(0|[1-9][0-9]{0,18})\.(0|[1-9][0-9]{0,18}))?:[0-9a-f]{1,32}")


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


def _tag(view, it, key, character, index, place=None):
    """A section screen carries its place's code instead of an index, its window and the selected row."""
    if not 0 <= index < 10**8:
        raise ValueError("Sheet position exceeds the screen hint")
    detail = f"{it.user.id}.{index}"
    if place:
        if not (0 <= place.window < 2**63 and 0 <= place.row < 2**63):
            raise ValueError("Section position exceeds the screen hint")
        # The longest IDs give up the selection first, then the window. The section always fits.
        detail = next(text for text in (f"{it.user.id}.{place.code}.{window}.{row}" for window, row in
                                        ((place.window, place.row), (place.window, 0), (0, 0)))
                      if screen_tags.fits("j" + key, it.channel_id, character, text))
    return screen_tags.tag(view, "j" + key, character, detail, ctx=it)


def _owned(tx, viewer):
    return tx.execute("SELECT name FROM characters WHERE character_id=? AND owner=?",
                      (viewer.character, viewer.user)).fetchone()


def _name(tx, viewer, kind, key, lang):
    name = contracts.name_of(tx, kind, key, viewer.character, viewer, "private")
    return localize(name, lang) if name else render("sheets_value", lang)


class Controls(announcer.View):
    def __init__(self, it):
        super().__init__(timeout=900)
        self.user = it.user.id
        self.channel = it.channel_id

    async def interaction_check(self, interaction):
        return await _allowed(interaction, self.user, self.channel)

    async def on_error(self, interaction, error, item):
        await replies.reply_error(interaction, error, interaction.client.db_path)

    def add(self, title, callback, *, disabled=False):
        button = discord.ui.Button(label=title, disabled=disabled)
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
            await callback(interaction, select.values[0])

        select.callback = picked
        self.add_item(select)


async def _allowed(it, user, channel):
    """A private screen answers only the person who opened it, in its channel."""
    return await replies.admit(it, audience.ACTOR, audience.About(channel=channel, actor=user, private=True),
                               channel=True)


def _arrows(view, count, index, key, character, lang):
    if index:
        view.add(render("sheets_previous", lang), partial(show, key=key, character=character, index=index-1))
    if index + 1 < count:
        view.add(render("sheets_next", lang), partial(show, key=key, character=character, index=index+1))


def _collection(tx, it, viewer, index, lang):
    rows = tx.execute("SELECT character_id, name FROM characters WHERE owner=? ORDER BY character_id",
                      (viewer.user,)).fetchall()
    if not rows:
        return render("sheets_empty", lang), None
    windows = limits.pages(rows, _BATCH)
    index = min(len(windows) - 1, index)
    controls = Controls(it)
    for number, name in windows[index]:
        controls.add(f"#{number} {name}", partial(show, character=number))
    _arrows(controls, len(windows), index, "list", None, lang)
    return render("sheets_list", lang), _tag(controls, it, "list", None, index)


def _forms(state, *, section=False):
    phase = "draft" if state.next is not None else "ready"
    allowed = ("always", phase, state.next) + (("section",) if section else ())
    return [form for form in contracts.sheet_forms() if form.fields and form.when in allowed]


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


def _checked(page):
    if (not isinstance(page, contracts.Page)
            or not all(isinstance(group, tuple) for group in (page.fields, page.lines, page.pages, page.sections))
            or not all(isinstance(pair, tuple) and len(pair) == 2 for pair in page.fields)
            or not all(isinstance(s, contracts.Section) and isinstance(s.rows, tuple) for s in page.sections)
            or len({s.key for s in page.sections}) != len(page.sections) or len(page.sections) > 10):
        raise TypeError("Malformed sheet_view page")
    rows = [row for section in page.sections for row in section.rows]
    content = (page.title, *page.lines, page.footer, *(v for pair in page.fields for v in pair))
    pairs = [pair for s in page.sections for pair in (*s.edits, *s.buttons)]
    texts = (*content, *page.pages,
             *(t for s in page.sections for t in (s.key, s.title, s.empty, s.add, s.remove, s.pick, s.pick_label,
                                                  s.full)),
             *(t for row in rows for t in (row.label, row.line, row.brief, *row.detail)),
             *(t for row in rows for pair in row.actions for t in pair), *(t for pair in pairs for t in pair))
    if (not all(isinstance(item, str) for item in texts)
            or not all(isinstance(s.edits, tuple) and isinstance(s.buttons, tuple) for s in page.sections)
            or not all(isinstance(pair, tuple) and len(pair) == 2 for pair in pairs)
            or not all(isinstance(s.form, (str, type(None))) for s in page.sections)
            or not all(isinstance(row, contracts.Row) and type(row.id) is int and 0 < row.id < 2**63
                       and isinstance(row.detail, tuple) and isinstance(row.actions, tuple)
                       and all(len(pair) == 2 for pair in row.actions)
                       for row in rows)):
        raise TypeError("sheet_view must return a Page of text")
    # A greyed button names one the row or section offers: a misspelt kind would grey nothing.
    offered = [(row.greyed, {kind for kind, _ in row.actions} | {"remove"}) for row in rows]
    offered += [(s.greyed, {target for target, _ in s.buttons}) for s in page.sections]
    if not all(isinstance(greyed, tuple) and all(isinstance(k, str) and k in kinds for k in greyed)
               for greyed, kinds in offered):
        raise TypeError("sheet_view greys a button it does not offer")
    return page, content


def _view_page(tx, viewer, index):
    page = _checked(contracts.sheet_view(tx, viewer.character, "", viewer, "private"))[0]
    index = min(index, max(0, len(page.pages) - 1))
    if index:
        page = _checked(contracts.sheet_view(tx, viewer.character, page.pages[index], viewer, "private"))[0]
    return page, index


def _row_line(row, marker=""):
    return f"{marker}#{row.id} {row.label}" + (f" · {row.line}" if row.line else "")


def _page(tx, it, viewer, index, lang):
    character = viewer.character
    page, index = _view_page(tx, viewer, index)
    content = _checked(page)[1]
    if not any(line.strip() for line in content):
        return render("action_gone", lang), None
    state = contracts.creation_state(tx, character)
    listed = []
    for section in page.sections:
        listed += [f"**{section.title}**", *(map(_row_line, section.rows) if section.rows else (section.empty,))]
    lines = [page.title, *(f"{name} · {value}" for name, value in page.fields), *page.lines, *listed,
             page.footer, *state.errors, *state.notes]
    view = Controls(it)
    _arrows(view, len(page.pages), index, "page", character, lang)
    key = page.pages[index] if page.pages else ""
    for section in page.sections:
        view.add(localize(section.title, lang),
                 partial(show, character=character, key="rows", place=Place(key, section.key)))
    if _forms(state):
        view.add(render("sheets_edit", lang), partial(show, character=character, key="edit"))
    if state.next is not None:
        view.add(render("sheets_finish", lang), partial(finish, character=character, index=index))
    view.add(render("sheets_delete", lang), partial(delete, character=character, index=index))
    view.add(render("sheets_list", lang), collection)
    return ("\n".join(localize(line, lang) for line in lines if line),
            _tag(view, it, "page", character, index))


def _pages(tx, viewer):
    return _checked(contracts.sheet_view(tx, viewer.character, "", viewer, "private"))[0].pages or ("",)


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
    """One section of a page: its rows, a select, Add, and Edit, Remove and actions for the selection."""
    character = viewer.character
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
    move = partial(show, character=character, key="rows")
    lines = [page.title, f"**{section.title}**"]
    for row in shown:
        lines += (_row_line(row, "▸ "), *row.detail) if row is selected else (_row_line(row),)
    lines += [] if shown else [section.empty]
    lines.append(f"{window+1}/{count}" if count > 1 else "")
    lines.append(section.full)
    view = Controls(it)
    if shown:
        view.choose(shown, here.row, localize(section.title, lang),
                    lambda interaction, row: move(interaction, place=here._replace(row=row)))
    if section.form and section.add:
        view.add(localize(section.add, lang), partial(edit, character=character, form_key=section.form,
                                                      place=here._replace(row=0)), disabled=bool(section.full))
    if section.pick:
        from engine.discord import picker  # the picker is drawn on top of this module
        view.add(localize(section.pick_label, lang) or render("sheets_pick", lang),
                 partial(picker.show, character=character, spot=picker.Spot(here._replace(window=0, row=0))),
                 disabled=bool(section.full))
    for target, title in section.buttons:
        greyed = target in section.greyed   # shown, not pressable now; a press that still arrives reaches the game
        if target.startswith("form:"):
            view.add(localize(title, lang), partial(edit, character=character, form_key=target[5:],
                                                    place=here._replace(row=0)), disabled=greyed)
        else:
            act = contracts.Change(target, character, (), "", {"section": section.key})
            view.add(localize(title, lang), partial(change, change=act, revision=revision, screen=here),
                     disabled=greyed)
    if selected:
        if section.form:
            view.add(render("sheets_edit", lang), partial(edit, character=character, form_key=section.form,
                                                          row=selected.id, place=here))
        for form_key, title in section.edits:
            view.add(localize(title, lang), partial(edit, character=character, form_key=form_key,
                                                    row=selected.id, place=here))
        for kind, title in (("remove", section.remove),) * bool(section.remove) + selected.actions:
            act = contracts.Change(kind, character, (), "", {"section": section.key, "row": selected.id})
            # The number may name something else by now, so the write holds only for what was shown.
            view.add(localize(title, lang), partial(change, change=act, revision=revision, screen=here),
                     disabled=kind in selected.greyed)
    if window:
        view.add(render("sheets_previous", lang), partial(move, place=here._replace(window=window-1, row=0)))
    if window + 1 < count:
        view.add(render("sheets_next", lang), partial(move, place=here._replace(window=window+1, row=0)))
    view.add(render("sheets_view", lang), partial(show, character=character, place=here))
    text = "\n".join(localize(line, lang) for line in lines if line)
    return text, _tag(view, it, "rows", character, 0, here)


def _draw(it, character=None, key="page", index=0, *, place=None, restore=None):
    """A place names its page by key. To restore a section, pass its (code, window, row)."""
    viewer = Viewer(str(it.user.id), character)
    with get_conn(it.client.db_path) as tx:
        lang = replies.language(tx, it)
        gone = render("action_gone", lang), None
        if character is not None and not _owned(tx, viewer):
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
            screen = contracts.restore_screen(tx, key, str(index), viewer, "private")
            if screen is None:
                return gone
            key = screen.key
            index = screen.state.get("index", index)
        if key not in SCREENS or not isinstance(index, int) or not 0 <= index < 10**8:
            return gone
        if key == "list":
            return _collection(tx, it, viewer, index, lang)
        if character is None:
            return gone
        if key in ("edit", "form"):
            state = contracts.creation_state(tx, character)
            return render("sheets_edit", lang), _editor(tx, it, viewer, index, state, lang)
        if key == "rows":
            return _rows(tx, it, viewer, place, lang) if place else gone
        return _page(tx, it, viewer, index, lang)


async def show(it, character, *, key="page", index=0, place=None):
    """Show the selected sheet page, section or editor after checking ownership."""
    return await replies.screen(it, *_draw(it, character, key, index, place=place))


async def collection(it):
    """List the presser's sheets in creation order."""
    return await show(it, None, key="list")


async def restore(it, custom):
    """A stale navigation control reopens its screen. It cannot repeat a write."""
    lang = replies.language(it.client.db_path, it)
    match = _TAG.fullmatch(custom) if len(custom) <= BARE_LIMIT else None
    if not match:
        return await replies.private(it, render("action_gone", lang))
    screen = match[1]
    channel, character, user, index = map(int, match.groups()[1:5])
    window, row = (int(match[6]), int(match[7])) if match[6] else (0, 0)
    modal = it.type is discord.InteractionType.modal_submit
    kind = None if modal else it.data.get("component_type")
    values = it.data.get("values") if kind == 3 else None
    picked = (isinstance(values, list) and len(values) == 1 and isinstance(values[0], str)
              and values[0].isdecimal() and values[0].isascii() and len(values[0]) <= 19)
    if (not modal and (it.type is not discord.InteractionType.component
                       or kind not in ((2, 3) if screen == "rows" else (2,)) or (kind == 3 and not picked))
            or max(channel, user) >= 2**64 or character >= 2**63 or (screen == "list") != (character == 0)
            or (screen == "rows") != bool(match[6]) or (screen == "rows" and index >= 10**4)
            or (modal and screen not in ("form", "rows")) or (not modal and screen == "form")
            or max(window, row, int(values[0]) if picked else 0) >= 2**63):
        return await replies.private(it, render("action_gone", lang))
    hint = (index, window, int(values[0]) if picked else row) if screen == "rows" else True
    if await _allowed(it, user, channel):
        if modal:
            with get_conn(it.client.db_path) as conn, one_tx(conn) as tx:
                saved = actions.recorded(tx, str(it.id))
            if saved:
                again = (partial(_redraw_rows, character=character, restore=hint) if screen == "rows"
                         else partial(redraw, character=character))
                return await present(it, saved, character, redraw=again)
        text, view = _draw(it, character or None, screen, index, restore=hint)
        # The ID cannot say which button of a section was pressed, so say that nothing was done.
        if view and (modal or (screen == "rows" and not picked)):
            text = render("action_again", lang) + "\n" + text
        return await replies.private(it, text, view)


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
    for target in targets:
        key, _, number = target.partition(":")
        if key == "list":
            text, view = _draw(it, key="list")
        elif key in ("sheet", "edit") and number.isdecimal():
            text, view = _draw(it, int(number), "page" if key == "sheet" else key)
        else:
            continue
        lines.append(text)
    return "\n".join(lines), view


async def start(it, name, variant, *, limit, confirm=None, asked=None):
    """Create a sheet with the command's collection limit and open it. A question the game asks first is stored
    like every other, so its Confirm still answers after a restart."""
    action = Action("start", data=dict(name=name, variant=variant, limit=limit))
    write = partial(contracts.start_sheet, name=name, variant=variant, limit=limit)
    ask = _ask(it, {"do": "start", "character": None, "name": name, "variant": variant, "limit": limit}, asked=asked)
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
        in_place = (terms.get("page") is not None or terms.get("screen") is not None) and replies.on_private_screen(it)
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


def _delete(call):
    if call.confirmed is None:
        return Outcome("needs", need=_delete_terms(call.tx, call.character, call.actor))
    return contracts.forget_sheet(call)


async def delete(it, character, *, confirm=None, index=None, asked=None):
    """Only a confirmed request can reach the cleanup contract."""
    def terms(context):
        return Expect(), _delete_terms(context.tx, character, context.request.actor)

    return await perform(it, Action("delete", character), _delete, confirm=confirm, preview=terms,
                         redraw=partial(redraw, removed=True),
                         ask=_ask(it, {"do": "delete", "character": character, "page": index}, danger=True,
                                  asked=asked))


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


def _asked_change(terms):
    saved = terms["change"]
    return contracts.Change(saved["kind"], saved["character"], tuple(contracts.Edit(**edit) for edit in saved["fields"]),
                            saved["reason"], saved["data"])


async def _again(it, button, asked):
    """A sheet question's Confirm with no live view, asked again from its stored terms as the live button would. A
    button with no stored question comes here only when an answer was saved for it (engine/discord/recovery.py), so
    the runner replays that answer before it would need any input: nothing is written."""
    if asked is None:
        def lost(call):
            raise RuntimeError("Missing input cannot authorize a write")

        return await perform(it, Action(button.kind, button.target), lost, confirm=button,
                             redraw=partial(redraw, character=button.target, removed=button.kind == "delete"))
    try:
        terms = asked.terms
        do, character = terms["do"], terms["character"]
        if do in ("finish", "delete"):
            page = terms["page"]
        elif do == "change":
            change_ = _asked_change(terms)
            revision, command = terms["revision"], terms["command"]
            screen = Place(**terms["screen"]) if terms["screen"] else None
        elif do == "start":
            name, variant, limit = terms["name"], terms["variant"], terms["limit"]
        elif do == "copy":
            name, limit = terms["name"], terms["limit"]
        else:
            raise KeyError(do)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise prompts.Unreadable(button.kind) from exc
    if do == "finish":
        return await finish(it, character, confirm=button, index=page, asked=asked)
    if do == "delete":
        return await delete(it, character, confirm=button, index=page, asked=asked)
    if do == "start":
        return await start(it, name, variant, limit=limit, confirm=button, asked=asked)
    if do == "copy":
        return await copy(it, character, name, limit=limit, confirm=button, asked=asked)
    return await change(it, change_, revision=revision, confirm=button, screen=screen, command=command, asked=asked)


def _back(it, terms):
    """The page or section a question replaced, as it is now."""
    if terms.get("screen"):
        return _draw(it, terms["character"], "rows", place=Place(**terms["screen"]))
    return _draw(it, terms["character"], "page", terms["page"])


asks("sheet", "sheet_view", _again, _back)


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
