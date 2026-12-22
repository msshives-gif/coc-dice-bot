"""Private sheet controls for commands that use the journal."""
from __future__ import annotations

import re
from functools import partial

import discord

from engine.discord import announcer, replies, screen_tags
from engine.discord.interactions import perform, present
from engine.storage.connection import get_conn
from engine.storage.generation import BARE_LIMIT
from engine.storage.one_tx import one_tx
from engine.table import actions, contracts
from engine.table.records import Action, Expect, Need, Outcome, Version, Viewer
from engine.text.i18n import Msg, localize, render
from engine.text.post_text import escape_markdown

_BATCH = 18
SCREENS = ("list", "page", "edit", "form")
_TAG = re.compile(r"screen:j(list|page|edit|form):([1-9][0-9]{0,19}):(0|[1-9][0-9]{0,18}):"
                  r"([1-9][0-9]{0,19})\.(0|[1-9][0-9]{0,7}):[0-9a-f]{1,32}")


def _tag(view, it, key, character, index):
    if not 0 <= index < 10**8:
        raise ValueError("Sheet position exceeds the screen hint")
    return screen_tags.tag(view, "j" + key, character, f"{it.user.id}.{index}", ctx=it)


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

    def add(self, title, callback):
        button = discord.ui.Button(label=title[:80])
        button.callback = callback
        self.add_item(button)


async def _allowed(it, user, channel):
    if it.user.id == user and it.channel_id == channel:
        return True
    lang = replies.language(it.client.db_path, it)
    reason = render("screen_channel", lang) if it.channel_id != channel else render("action_gone", lang)
    await replies.private(it, reason)
    return False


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
    count = (len(rows) + _BATCH - 1) // _BATCH
    index = min(count - 1, index)
    controls = Controls(it)
    for number, name in rows[index*_BATCH:(index+1)*_BATCH]:
        controls.add(f"#{number} {name}", partial(show, character=number))
    _arrows(controls, count, index, "list", None, lang)
    return render("sheets_list", lang), _tag(controls, it, "list", None, index)


def _forms(state):
    phase = "draft" if state.next is not None else "ready"
    return [form for form in contracts.sheet_forms()
            if form.fields and form.when in ("always", phase, state.next)]


def _editor(tx, it, viewer, index, state, lang):
    forms = _forms(state)
    count = max(1, (len(forms) + _BATCH - 1) // _BATCH)
    index = min(index, count - 1)
    view = Controls(it)
    character = viewer.character
    for form in forms[index*_BATCH:(index+1)*_BATCH]:
        view.add(_name(tx, viewer, "form", form.key, lang),
                 partial(edit, character=character, form_key=form.key, index=index))
    _arrows(view, count, index, "edit", character, lang)
    view.add(render("sheets_view", lang), partial(show, character=character))
    return _tag(view, it, "edit", character, index)


def _page(tx, it, viewer, index, lang):
    character = viewer.character
    page = contracts.sheet_view(tx, character, "", viewer, "private")
    index = min(index, max(0, len(page.pages) - 1))
    if index:
        page = contracts.sheet_view(tx, character, page.pages[index], viewer, "private")
    if (not isinstance(page, contracts.Page)
            or not all(isinstance(group, tuple) for group in (page.fields, page.lines, page.pages))
            or not all(isinstance(pair, tuple) and len(pair) == 2 for pair in page.fields)):
        raise TypeError("Malformed sheet_view page")
    content = (page.title, *page.lines, page.footer, *(v for pair in page.fields for v in pair))
    if not all(isinstance(item, str) for item in (*content, *page.pages)):
        raise TypeError("sheet_view must return a Page of text")
    if not any(line.strip() for line in content):
        return render("action_gone", lang), None
    state = contracts.creation_state(tx, character)
    lines = [page.title, *(f"{name} · {value}" for name, value in page.fields), *page.lines, page.footer,
             *state.errors, *state.notes]
    view = Controls(it)
    _arrows(view, len(page.pages), index, "page", character, lang)
    if _forms(state):
        view.add(render("sheets_edit", lang), partial(show, character=character, key="edit"))
    if state.next is not None:
        view.add(render("sheets_finish", lang), partial(finish, character=character))
    view.add(render("sheets_delete", lang), partial(delete, character=character))
    view.add(render("sheets_list", lang), collection)
    return ("\n".join(localize(line, lang) for line in lines if line),
            _tag(view, it, "page", character, index))


def _draw(it, character=None, key="page", index=0, *, restore=False):
    viewer = Viewer(str(it.user.id), character)
    with get_conn(it.client.db_path) as tx:
        lang = replies.language(tx, it)
        gone = render("action_gone", lang), None
        if character is not None and not _owned(tx, viewer):
            return gone
        if restore:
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
        return _page(tx, it, viewer, index, lang)


async def show(it, character, *, key="page", index=0):
    """Show the selected sheet page or editor after checking ownership."""
    return await replies.private(it, *_draw(it, character, key, index))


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
    channel, character, user, index = map(int, match.groups()[1:])
    modal = it.type is discord.InteractionType.modal_submit
    if (not modal and (it.type is not discord.InteractionType.component or it.data.get("component_type") != 2)
            or max(channel, user) >= 2**64 or character >= 2**63 or (screen == "list") != (character == 0)
            or modal != (screen == "form")):
        return await replies.private(it, render("action_gone", lang))
    if await _allowed(it, user, channel):
        if modal:
            with get_conn(it.client.db_path) as conn, one_tx(conn) as tx:
                saved = actions.recorded(tx, str(it.id))
            if saved:
                return await present(it, saved, character, redraw=partial(redraw, character=character))
        text, view = _draw(it, character or None, screen, index, restore=True)
        if modal:
            text = render("action_again", lang) + "\n" + text
        return await replies.private(it, text, view)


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


async def start(it, name, variant, *, limit):
    """Create a sheet with the command's collection limit and open it."""
    action = Action("start", data=dict(name=name, variant=variant, limit=limit))
    write = partial(contracts.start_sheet, name=name, variant=variant, limit=limit)
    return await perform(it, action, write, redraw=redraw,
                         preview=lambda ctx: actions.preview_input(ctx, write, Expect()))


async def copy(it, character, name, *, limit):
    """Give the copy a new name and open its own page."""
    action = Action("copy", character, data=dict(name=name, limit=limit))
    write = partial(contracts.copy_sheet, name=name, limit=limit)
    return await perform(it, action, write, redraw=redraw,
                         preview=lambda ctx: actions.preview_input(ctx, write, Expect()))


def _finish_terms(context):
    state = contracts.creation_state(context.tx, context.request.action.character)
    return (Expect(), state.need) if state.need else None


async def finish(it, character, *, confirm=None):
    """The game rechecks completion, including any reasons to ask first."""
    return await perform(it, Action("finish", character), contracts.finish_sheet, confirm=confirm,
                         preview=_finish_terms, redraw=partial(redraw, character=character))


def _delete_terms(tx, character, actor):
    name, = _owned(tx, Viewer(actor, character))
    prompt = Msg("sheets_delete_ask", name=escape_markdown(name), id=character)
    return Need(("delete",), prompt, {"name": name})


def _delete(call):
    if call.confirmed is None:
        return Outcome("needs", need=_delete_terms(call.tx, call.character, call.actor))
    return contracts.forget_sheet(call)


async def delete(it, character, *, confirm=None):
    """Only a confirmed request can reach the cleanup contract."""
    def terms(context):
        return Expect(), _delete_terms(context.tx, character, context.request.actor)

    return await perform(it, Action("delete", character), _delete, confirm=confirm, preview=terms,
                         redraw=partial(redraw, removed=True))


def _expect(character, revision):
    return Expect((Version("sheet", character, revision),))


def register_change(bot, kind):
    """Register a command's input-free sheet change for restart recovery."""
    if kind in ("edit", "start", "copy", "delete", "finish", "start_test", "answer", "answer_p"):
        raise ValueError("Reserved sheet action")
    bot.sheet_changes.add(kind)


async def change(it, change, *, revision=None, confirm=None):
    """Submit all typed fields together. A blank remains a blank for the game."""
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

    return await perform(it, change.action(), write, expect=expect, preview=terms, confirm=confirm,
                         redraw=partial(redraw, character=character))


class SheetForm(announcer.Modal):
    LABELS = True

    def __init__(self, tx, it, viewer, form, index, lang):
        super().__init__(title=_name(tx, viewer, "form", form.key, lang)[:45], timeout=900)
        self.owner_id, self.channel = it.user.id, it.channel_id
        self.character = viewer.character
        self.form_key = form.key
        keys = tuple(field.key for field in form.fields)
        values = contracts.read_values(tx, self.character, keys, viewer, "private", "edit")
        self.revision = values.revision
        by_row = {(v.key, v.row): v for v in values.items}
        definitions = {item.key: item for item in contracts.value_list()}
        self.inputs = []
        for field in form.fields:
            value = by_row[field.key, field.row]
            title = _name(tx, viewer, "value", field.key, lang)
            entry = definitions[field.key].entry
            if entry == "signed":
                current = value.now if value.now is not None else "—"
                hint = render("sheets_signed", lang, value=current)
                control = self.add_text(title[:45], max_length=4000, placeholder=hint[:100])
            else:
                hint = field.what_blank_does or (value.blank.text if value.blank else "")
                control = self.add_text(title[:45], value.stored, max_length=4000,
                                        description=localize(hint, lang)[:100] or None)
            self.inputs.append((field, entry, control))
        _tag(self, it, "form", self.character, index)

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
            return await show(interaction, self.character)
        edits = contracts.Change("edit", self.character, tuple(fields), "", {"form": self.form_key})
        return await change(interaction, edits, revision=self.revision)

    async def on_error(self, interaction, error):
        await replies.reply_error(interaction, error, interaction.client.db_path)


async def edit(it, character, form_key, *, index=0):
    """Open an available form with the stored values of its exact rows."""
    viewer = Viewer(str(it.user.id), character)
    modal = None
    with get_conn(it.client.db_path) as conn, one_tx(conn) as tx:
        lang = replies.language(conn, it)
        if _owned(tx, viewer):
            for form in _forms(contracts.creation_state(tx, character)):
                if form.key == form_key:
                    modal = SheetForm(tx, it, viewer, form, index, lang)
                    break
    if modal is None:
        return await replies.private(it, render("action_gone", lang))
    return await it.response.send_modal(modal)
