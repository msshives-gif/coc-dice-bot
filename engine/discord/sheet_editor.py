"""Private editor pages. The game declares the layout, values and allowed operations at the revision shown."""
from __future__ import annotations

from functools import partial

import discord

from engine import launch
from engine.storage import builds
from engine.discord import (
    announcer, confirm, controls, form_drafts, interactions, step_layout, open_build, replies, screen_tags,
    sheet_page, sheets, sheet_viewer,
)
from engine.discord.channels import at_channel
from engine.discord.sheet_fields import add_field, box_marker, capture, operation, submitted
from engine.errors import CharacterError, StaleScreen
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import action_preview, authority, contracts as C, receipts
from engine.table.records import Expect, Outcome
from engine.text import limits
from engine.text.i18n import localize, render


def _tag(view, viewer, key, index, *, marker=""):
    return screen_tags.tag(view, key, viewer.character, f"{viewer.user}.{index}", ctx=view, marker=marker)


def draw(tx, path, viewer, index, back=None):
    if not sheet_viewer._owned(tx, viewer):
        return render("action_gone", viewer.lang), None
    model = C.sheet_editor(tx, viewer, index)
    return "", EditorView(path, viewer, index, model, back)


def panel(path, viewer, index=0, *, back=None):
    """Enter from an adjacent screen, including creation. ``back``: the host's way back to where it opened the
    editor, kept through the editor's pages, forms and menu: ``back.attach(view)`` adds it to each page drawn."""
    with get_conn(path) as tx:
        _, view = draw(tx, path, viewer, index, back)
    if view is None:
        raise CharacterError(render("action_gone", viewer.lang))
    return view.card, view


async def stale(it, lang, redraw, fallback=None):
    """Return to the current page, or the editor if that step no longer exists."""
    if builds.current.get():
        return await open_build.expired(it, build=builds.current.get().build)
    for attempt in (redraw, fallback):
        if attempt:
            try:
                embed, view = attempt()
                return await replies.edit_private(it, render("screen_stale", lang), view, embed=embed, fallback=True)
            except CharacterError:
                continue
    return await replies.private(it, render("action_gone", lang))


async def _link(it, key, viewer, revision, *, path, **kwargs):
    game = launch.current()
    callback = game.resolve_target("commands.editor_link", game.commands.editor_link)
    return await callback(it, key, viewer, revision, path=path, **kwargs)


class EditorView(sheets.Controls):
    def __init__(self, path, viewer, index, model, back=None):
        super().__init__(viewer)
        self.path, self.viewer, self.index = path, viewer, index
        self.channel_id = viewer.channel
        self.rev = model.revision
        self.card = sheet_page.card(model.page, model.page.lines)
        if model.refresh_on_form:
            self.form_fields = self._refresh_card
        kinds = {}
        self.retry_forms = model.retry_forms
        self.form_buttons = {}
        for item in model.buttons:
            press = partial(self.press, item=item, model=model)
            press.defer_update = item.defer_update
            button = self.add(item.title, press, row=item.row,
                              emoji=item.emoji, style=discord.ButtonStyle[item.style], disabled=item.disabled)
            setattr(self, item.key + "_button", button)
            self.form_buttons[item.key] = button
            if item.key == model.forward:
                kinds[button] = "step"
        if model.forward:
            step_layout.colours(self.children, kinds, True)
        if model.actions:
            actions = {item.key: item for item in model.actions}

            async def choose_action(it, key):
                if key not in actions or actions[key].disabled:
                    return await replies.refuse(it, "gone", self.path)
                await self.press(it, item=actions[key], model=model)

            self.edit_select = self.choose_keys(
                [(key, item.title, "") for key, item in actions.items()], None, model.actions_title, choose_action,
                row=1, icons={key: item.emoji or None for key, item in actions.items()})
        if model.options:
            selected = next((k for k, _, _, chosen in model.options if chosen), None)
            menu = self.choose_keys([(k, title, "") for k, title, *_ in model.options], selected, model.placeholder,
                                    partial(self.choose_one, key=model.menu), row=2,
                                    icons={k: icon or None for k, _, icon, _ in model.options})
            setattr(self, model.menu + "_select", menu)
        _tag(self, viewer, "jedit", index)
        self.back = back
        if back is not None:
            back.attach(self)

    def retry_form(self, custom):
        """Use the original form marker only to select a normal, freshly checked editor opener."""
        matches = [b for b in self.retry_forms if screen_tags.marked(custom, box_marker(b.key))]
        if len(matches) != 1:
            return ""
        item, = matches
        button = self.add(item.title, partial(self.press, item=item, model=None), row=item.row)
        self.form_buttons[item.key] = button
        # The other controls are already tagged. A second restart can offer this shortcut again.
        _tag(self, self.viewer, "jedit", self.index, marker=box_marker(item.key))
        return item.key

    def _refresh_card(self, message):
        with get_conn(self.path) as tx:
            current = C.sheet_editor(tx, self.viewer, self.index)
        if current.revision != self.rev:
            return {}  # Never put newer sheet values over older controls.
        card = sheet_page.card(current.page, current.page.lines)
        return {"embed": card} if card != message.embeds[0] else {}

    def redraw(self):
        return panel(self.path, self.viewer, self.index, back=self.back)

    async def choose_one(self, it, value, *, key):
        form = C.Form(key, "menu", (), revision=self.rev)
        await save(it, self.path, self.viewer, form, (C.Edit(key, "set", value),), self.redraw)

    async def press(self, it, *, item, model):
        character = self.viewer.character
        try:
            if item.route == "page":
                embed, view = panel(self.path, self.viewer, item.index, back=self.back)
                return await replies.edit_private(it, "", view, embed=embed, fallback=True)
            if item.route == "section":
                return await sheets.show(it, character, key="rows",
                                         place=sheet_viewer.Place(item.page, item.key, editor=self.index))
            if item.route == "link":
                return await _link(it, item.key, self.viewer, self.rev, path=self.path)
            if item.route == "write":
                return await write(it, character=character, key=item.key, revision=self.rev, token=model.token,
                                   index=self.index,
                                   refresh_terms=item.refresh_terms)
            with get_conn(self.path) as conn, one_tx(conn) as tx:
                form = C.editor_form(tx, self.viewer, item.key)
            if form is None:
                return await stale(it, self.viewer.lang, self.redraw)
            return await it.response.send_modal(EditorForm(self.path, self.viewer, form, self.index,
                                                           back=self.redraw if self.back is not None else None))
        except StaleScreen:
            return await stale(it, self.viewer.lang, self.redraw)
        except CharacterError as exc:
            return await replies.reply_error(it, exc, self.path)


class EditorForm(announcer.Modal):
    """A game may return to a creation step by supplying its redraw at the hand-off."""
    def __init__(self, path, viewer, form, index=0, *, back=None):
        super().__init__(title=limits.fit(form.title, limits.FORM_TITLE, separators=()), timeout=900)
        self.path, self.viewer, self.form = path, viewer, form
        self.channel_id = viewer.channel
        self.rev = form.revision
        self.redraw = back or partial(panel, path, viewer, index)
        self.inputs = {}
        for field in form.fields:
            self.inputs[field.key] = control = add_field(self, field, viewer.lang)
            setattr(self, field.key + "_input", control)
        form_drafts.mark_inputs(self.inputs.values(), form.key)
        _tag(self, viewer, "jform", index, marker=box_marker(form.key))

    async def interaction_check(self, interaction):
        capture(self, interaction)
        return await sheet_viewer.allowed(interaction, int(self.viewer.user), self.viewer.channel)

    @at_channel(1, autocomplete=False)
    async def on_error(self, interaction, error):
        if isinstance(error, StaleScreen):
            return await stale(interaction, self.viewer.lang, self.redraw, partial(panel, self.path, self.viewer))
        await replies.reply_error(interaction, error, self.path)

    async def on_submit(self, interaction):
        edits = tuple(operation(f, f.style, submitted(interaction, self.inputs[f.key])) for f in self.form.fields)
        await save(interaction, self.path, self.viewer, self.form, edits, self.redraw,
                   form_id=getattr(self, "build_ids", {}).get(controls.bare(self.custom_id), controls.bare(self.custom_id)))


def _value(field):
    return "" if field.initial is None else str(field.initial)


async def _refused(it, path, viewer, form, redraw, error, edits):
    if builds.current.get():
        return await replies.reply_error(it, error, path)
    lang = viewer.lang
    old = {f.key: _value(f) for f in form.fields}
    stale_form = isinstance(error, StaleScreen)
    body = render("screen_stale", lang) if stale_form else replies.error_text(error, lang, path)
    with get_conn(path) as tx:
        if not sheet_viewer._owned(tx, viewer):
            return await replies.private(it, render("action_gone", lang))
        current = C.editor_form(tx, viewer, form.key, preview=True) if old else None
    if current:
        changed = [localize(f.caption, lang) for f in current.fields if _value(f) != old.get(f.key)]
        if changed:
            body += "\n" + render("editor_fields_changed", lang, fields=", ".join(changed))
    if form.unsaved_label:
        entries = [f"{e.key} {discord.utils.escape_markdown(str(e.value)) if e.value else '—'}"
                   for e in edits if e.value != old.get(e.key)]
        if entries:
            body += "\n" + form.unsaved_label + "\n" + ", ".join(entries)
    if current and not stale_form:
        return await replies.private(it, body)
    try:
        embed, view = redraw()
    except CharacterError:
        embed, view = panel(path, viewer)
    return await replies.edit_private(it, body, view, embed=embed, fallback=True)


async def save(it, path, viewer, form, edits, redraw, *, form_id=None):
    try:
        if form.before:
            with get_conn(path) as tx:
                saved = receipts.editor_saved(tx, it.id, form_id)
            if not saved:
                handled = await _link(it, form.before, viewer, form.revision, path=path, edits=edits, back=redraw)
                if handled:
                    return
        with get_conn(path) as conn, one_tx(conn) as tx:
            if not sheet_viewer._owned(tx, viewer):
                raise CharacterError(render("action_gone", viewer.lang))
            saved = receipts.editor_saved(tx, it.id, form_id)
            if not saved:
                result = C.editor_save(tx, viewer, form, edits)
                receipts.remember_editor(tx, it.id, viewer.character, form=form_id, changed=result.changed)
    except (StaleScreen, CharacterError) as exc:
        return await _refused(it, path, viewer, form, redraw, exc, edits)
    if saved:
        def again(interaction, outcome):
            try:
                card, view = redraw()
                view.card = card  # creation steps can return the card separately
                return "", view
            except CharacterError:
                return sheets.redraw(interaction, outcome)

        return await interactions.present(it, saved, viewer.character, redraw=again)

    async def display():
        embed, view = redraw()
        # A screen drawn again may lead with a line of its own (a host's: say, terms that changed meanwhile).
        text = "\n".join([*filter(None, (getattr(view, "lead", ""),)),
                          *(localize(line, viewer.lang) for line in result.notices)])
        return await replies.edit_private(it, text, view, embed=embed, fallback=True)

    return await replies.committed(it, display(), path=path, stage="private")


def _back(it, terms):
    game = launch.current()
    if terms.get("origin") and game.commands.editor_return:
        step = game.resolve_target("commands.editor_return", game.commands.editor_return)
        try:
            embed, view = step(it, terms["character"], terms["origin"])
            return "", view, {"embed": embed}
        except CharacterError:
            pass  # no longer at that step
    if terms.get("listing"):
        return sheets.draw(it, key="list", listing=terms["listing"])
    return sheets.draw(it, terms["character"], "edit", terms["index"])


async def _again(it, button, asked):
    return await write(it, **{k: v for k, v in asked.terms.items() if k not in ("do", "shown")}, button=button, asked=asked)


async def write(it, *, character, key, revision, token, index=0, listing=None,
                origin=None, refresh_terms=False, button=None, asked=None):
    """Both entry points use the same revision and question, including recovered confirmations."""
    terms = dict(do="editor", character=character, key=key, revision=revision, token=token, index=index)
    if refresh_terms:
        await replies.defer_private(it)
        terms["refresh_terms"] = True
    if origin:
        terms["origin"] = origin
    if listing:
        terms["listing"] = listing
    lang = replies.language(it.client.db_path, it)
    data = dict(key=key, lang=lang, revision=revision)
    reopen = asked is not None and refresh_terms
    if reopen:
        # Only the new live view can confirm this review. A recovered press always has
        # a new interaction ID, so the runner replaces the question under the same lock.
        data["review"] = str(it.id)
    change = C.Change("editor", character, (), "", data)
    writer = partial(C.make_change, change=change)
    expect = Expect.sheet(character, revision, token)

    def preview(context):
        current = C.screen_revision(context.sheet, token)
        if current != revision and not refresh_terms:
            raise authority.Cancel(Outcome("refused", why="editor_changed"))
        terms_now = action_preview.preview_input(context, writer, Expect.sheet(character, current, token))
        if terms_now is None:
            raise authority.Cancel(Outcome("refused", why="editor_changed"))
        return terms_now

    def redraw(interaction, result):
        destination = next((tag.split(":", 1)[1] for tag in result.redraw if tag.startswith("editor_step:")), None)
        origin = dict(step=destination, state={}) if destination else None
        screen, view, *fields = _back(interaction, {**terms, "origin": origin})
        if fields:
            view.card = fields[0]["embed"]
        receipt = launch.current().commands.editor_receipt
        if (receipt and any(tag.startswith("link:") for tag in result.redraw) and result.status == "done" and view is not None
                and not builds.current.get()):
            attach = launch.current().resolve_target("commands.editor_receipt", receipt)
            screen = "\n".join(filter(None, (screen, attach(interaction, character, view))))
        return screen, view

    async def after(interaction, result):
        if key == "archive":
            from engine.discord import transfer
            await transfer.retired(interaction, character, "archived")

    # The game's Need can mark the last lines of an overflowing quote with shown["final_block"].
    ask = confirm.Ask("editor", terms, danger=True, what=key, stale_key="screen_stale",
                      attach_overflow=refresh_terms or key == "archive",
                      in_place=asked.in_place if asked else (replies.on_private_screen(it) or bool(builds.current.get())))
    return await interactions.perform(it, change.action(), writer, expect=expect, preview=preview,
                                      confirm=button, ask=ask, redraw=redraw, after=after, reopened=reopen)


confirm.asks("editor", "sheet_edit", _again, _back, shared=True)
