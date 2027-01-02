"""Sheet pages, sections, editor and list. Recheck owner or read-only GM access on every press."""
from __future__ import annotations

import re
from dataclasses import asdict, replace
from functools import partial
from weakref import WeakValueDictionary

import discord

from engine import launch
from engine.game import resolve
from engine.storage import builds
from engine.discord import announcer, controls, open_build, registry, replies, screen_tags, sheet_page
from engine.discord import delivery, form_drafts, sheet_fields
from engine.discord.sheet_fields import add_field, capture, operation, submitted
from engine.discord.post_views import drop_buttons
from engine.text import limits
from engine.discord.interactions import perform, present
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import action_preview, audience, authority, contracts, exceptions_log, housekeeping, receipts
from engine.table.records import Action, Expect, Need, Outcome, Viewer
from engine.text.i18n import Msg, localize, render
from engine.text.post_text import display_name
from engine.text.preferences import get_language
from engine.discord.sheet_navigation import tag, _row_line, _tabs
from engine.discord.sheet_viewer import (
    Place, _viewing, _owned, _may_see, _name, _uses, allowed, _forms, _place, _view_page, _pages, _find,
)
from engine.discord.sheet_questions import _finish_terms, _ask

_BATCH = 18  # buttons a page of the list or the editor, with room for the arrows and View sheet
# The same opt-in gates the incoming ID and the destination returned by restore_screen.
SCREENS = {"list": "sheet_list", "page": "sheet_view", "edit": "sheet_edit", "form": "sheet_edit", "rows": "sheet_view"}
# A tab's own ID names the page it opens, so a press after a restart opens that page ("tab" draws a "page").
# A GM's page includes the campaign. A positional choice carries .r<revision>, compact rows a trailing .c.
_TAG = re.compile(r"screen:j(list|page|tab|edit|form|rows|open|sec):([1-9][0-9]{0,19}):(0|[1-9][0-9]{0,18}):"
                  r"([1-9][0-9]{0,19})\.(0|[1-9][0-9]{0,7})(?:\.(0|[1-9][0-9]{0,18})\.(0|[1-9][0-9]{0,18})"
                  r"(?:\.([1-9][0-9]{0,18}))?|\.([1-9][0-9]{0,18}))?(?:\.r([0-9]{1,19}))?(\.c)?:[0-9a-f]{1,32}")
TAB = "screen:jtab:"


class Controls(announcer.View):
    """A screen's buttons, for the person it was shown to. A public page (a sheet posted in the channel) loses
    them when their time is up."""

    _holders = WeakValueDictionary()

    def __init__(self, it, *, public=False):
        super().__init__(timeout=900)
        if isinstance(it, contracts.Viewing):
            self.user, self.channel = int(it.user), it.channel
        else:
            self.user = builds.owner(it.user.id)
            self.channel = getattr(it, "channel_id", None)
        self.public = public
        self.form_buttons = {}
        self.selection_changed = False
        self.message = None
        self.card = None   # a page drawn as a card goes with its controls

    async def interaction_check(self, interaction):
        return await allowed(interaction, self.user, self.channel, public=self.public)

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

    def add(self, title, callback, *, row=None, disabled=False, emoji=None, style=discord.ButtonStyle.secondary):
        button = discord.ui.Button(label=title, row=row, disabled=disabled, emoji=emoji or None, style=style)
        button.callback = callback
        button.full_title = title
        self.add_item(button)
        # A label is a name, not a list; two different buttons never read the same once fitted.
        titled = [item for item in self.children if hasattr(item, "full_title")]
        for item, text in zip(titled, limits.distinct([item.full_title for item in titled], limits.BUTTON_LABEL,
                                                      separators=())):
            item.label = text
        return button

    def choose(self, rows, selected, placeholder, callback):
        """One option per row. The callback receives the chosen row number."""
        # The number tells two rows with the same label apart. A row's line lists its parts with " · " and a
        # list inside a part (the wounds behind a condition) with "; ".
        self.choose_keys([(str(row.id), f"#{row.id} {row.label}", row.brief or row.line) for row in rows],
                         str(selected), placeholder, lambda interaction, value: callback(interaction, int(value)),
                         separators=(*limits.SEPARATORS, "; "))

    def choose_keys(self, options, selected, placeholder, callback, *, separators=limits.SEPARATORS, row=None,
                    icons=None, multiple=1):
        """One option per (value, label, description). The callback receives the chosen value."""
        labels = limits.distinct([label or value for value, label, _ in options], limits.OPTION_TEXT, separators=())
        select = discord.ui.Select(row=row, placeholder=limits.fit(placeholder, limits.PLACEHOLDER, separators=()), options=[
            discord.SelectOption(label=text, value=value, default=value == selected, emoji=(icons or {}).get(value),
                                 description=limits.fit(line, limits.OPTION_TEXT, separators=separators) or None)
            for (value, _, line), text in zip(options, labels)])

        select.max_values = multiple

        async def picked(interaction):
            values = tuple(select.values)
            if multiple > 1:
                return await callback(interaction, values)
            if len(values) != 1:
                return await replies.refuse(interaction, "gone", interaction.client.db_path)
            await callback(interaction, select.values[0])

        select.callback = picked
        self.add_item(select)
        return select


def _arrows(view, count, index, key, character, lang, campaign=None):
    if index:
        view.add(render("sheets_previous", lang), partial(show, key=key, character=character, index=index-1,
                                                          campaign=campaign, opener=view.user))
    if index + 1 < count:
        view.add(render("sheets_next", lang), partial(show, key=key, character=character, index=index+1,
                                                      campaign=campaign, opener=view.user))


def _editor(tx, it, viewer, index, state, lang):
    windows = limits.pages(_forms(state), _BATCH)
    index = min(index, len(windows) - 1)
    view = Controls(it)
    character = viewer.character
    for form in windows[index]:
        button = view.add(_name(tx, viewer, "form", form.key, lang),
                          partial(edit, character=character, form_key=form.key, index=index))
        view.form_buttons[form.key] = button
        if form.box:
            screen_tags.tag_item(button, "jedit", character, f"{view.user}.{index}", ctx=it,
                                 marker=sheet_fields.box_marker(form.key))
    _arrows(view, len(windows), index, "edit", character, lang)
    view.add(render("sheets_view", lang), partial(show, character=character))
    return tag(view, it, "edit", character, index)


async def acknowledge(it, *, character, campaign, entry, index):
    action = Action("sheet.acknowledge", character, data={"entry": entry})
    await perform(it, action, exceptions_log.clear, campaign=campaign, announce=False,
                  redraw=lambda ctx, result: draw(ctx, character, index=index, campaign=campaign))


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
        if section.heading:
            continue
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
        if section.heading:
            scope = f".{campaign}" if campaign is not None else ""
            detail = f"{view.user}.{Place(key, section.key).code}.0.0{scope}"
            if not screen_tags.fits("jopen", it.channel_id, character, detail):
                detail = ""  # cannot restore safely without the campaign
            screen_tags.tag_item(view.children[-1], "jopen", character, detail, ctx=it)
    if edits and state is not None and _uses("sheet_edit") and _forms(state):
        view.add(render("sheets_edit", lang), partial(show, character=character, key="edit"))
    if edits and state is not None and state.next is not None and _uses("confirm") and game.finish_sheet:
        view.add(render("sheets_finish", lang), partial(finish, character=character, index=index))
    if edits and not game.sheet_entries and _uses("confirm") and (game.delete_sheet or game.forget_sheet):
        blocked = contracts._read("delete_refusal", tx, character) if game.delete_refusal else None
        if blocked and not public:
            note = localize(blocked, lang)
        view.add(render("sheets_delete", lang), partial(delete, character=character, index=index),
                 disabled=bool(blocked))
    if edits and not game.sheet_entries and _uses("sheet_list"):
        view.add(render("sheets_list", lang), collection)
    if not public and not builds.current.get() and game.texts.exceptions and (flag := exceptions_log.latest(tx, character)):
        after.append(flag[1])
        if not edits and campaign is not None:
            button = view.add(render(game.texts.exceptions.clear, lang),
                              partial(acknowledge, character=character, campaign=campaign, entry=flag[0], index=index))
            detail = f"{builds.owner(it.user.id)}.{index}.{campaign}"
            if screen_tags.fits("jpage", it.channel_id, character, detail):
                screen_tags.tag_item(button, "jpage", character, detail, ctx=it, marker="ac")
    if links := game.commands.sheet_links:
        resolve(links)(tx, it, viewer, key, view)
    if sheet_page.is_card(page):
        lines = [localize(line, lang) for line in (*page.lines, *listed, *after)]
        view.card = sheet_page.card(sheet_page.localized(page, lang), lines, public=public)
        return note, tag(view, it, "page", character, index, campaign=campaign)
    lines = [note, page.title, *(f"{name} · {value}" for name, value in page.fields), *page.lines, *listed,
             page.footer, *after]
    return ("\n".join(localize(line, lang) for line in lines if line),
            tag(view, it, "page", character, index, campaign=campaign))


def draw(it, character=None, key="page", index=0, *, place=None, restore=None, public=False, campaign=None,
          opened=None, listing=None):
    """Reread access. A GM's page names its campaign. Restore a section by (code, window, row)."""
    if (press := builds.current.get()) and (key == "list" or character != press.build.character):
        raise builds.Expired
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
            from engine.discord import sheet_list  # the list uses Controls and opens sheets
            return sheet_list.draw(tx, it, viewer, index, listing) if character is None else gone
        if character is None:
            return gone
        if key == "page" and not public and viewer.access == audience.EDIT and _uses("step_entry"):
            from engine.discord import steps  # the step frame uses sheet controls
            if draft := steps.draw(tx, it, character):
                return draft
        if key in ("edit", "form"):
            if launch.current().sheet_editor:
                from engine.discord import sheet_editor
                return sheet_editor.draw(tx, it.client.db_path, viewer, index)
            if not launch.current().creation_state:
                return gone
            state = contracts.creation_state(tx, character)
            return render("sheets_edit", lang), _editor(tx, it, viewer, index, state, lang)
        if key == "rows":
            from engine.discord import sections
            return sections.draw(tx, it, viewer, place, lang, opened) if place else gone
        return _page(tx, it, viewer, index, lang, public)


async def show(it, character, *, key="page", index=0, place=None, campaign=None, opener=None, opened=None):
    """Show the selected sheet page, section or editor, to someone who may see the sheet (a GM: for ``campaign``)."""
    if character is not None and not await _may_see(it, character, campaign, held=opener == builds.owner(it.user.id),
                                                    answer=lambda it, text: replies.screen(it, text)):
        return None
    def page():
        text, view = draw(it, character, key, index, place=place, campaign=campaign, opened=opened)
        return text, None, view
    if (key == "edit" or key == "page" and _uses("step_entry")) and await open_build.resume(it, character, page):
        return
    text, _, view = page()
    return await replies.screen(it, text, view)


async def collection(it, *, category=None):
    """List the presser's sheets, optionally starting on one category."""
    await replies.defer_private(it)
    if launch.current().housekeeping:
        from engine.discord import transfer
        await transfer.refresh(it)
    listing = {"category": category} if category is not None else None
    return await replies.screen(it, *draw(it, key="list", listing=listing))


def _redraw_rows(it, result, *, character, screen=None, restore=None, opened=None):
    """After a section write, return to the section. A game's "row:<n>" target selects that row."""
    if "list" in result.redraw:
        return redraw(it, result, character=character, removed=True)
    if result.why == "remove_changed":
        # The refusal explains the changed sheet. Require a fresh choice even if the old ID still exists.
        return draw(it, character, "rows", place=screen._replace(row=0))
    row = next((int(t[4:]) for t in result.redraw
                if t.startswith("row:") and t[4:].isdecimal() and t[4:].isascii() and int(t[4:]) < 2**63), None)
    if row is not None:
        # The target belongs to the revision the writer committed or inspected on refusal.
        opened = next((int(t[9:]) for t in result.redraw if t.startswith("revision:")), -1 if row else None)
    if restore:
        return draw(it, character, "rows", restore=(*restore[:2], restore[2] if row is None else row, *restore[3:]), opened=opened)
    return draw(it, character, "rows", place=screen if row is None else screen._replace(row=row), opened=opened)


def redraw(it, result, *, character=None, removed=False, editor_index=0):
    """Prefer explicit sheet destinations. The receipt also identifies a new sheet."""
    targets = result.redraw or (("list",) if removed else ())
    if not targets:
        return draw(it, result.made.character or character)
    lines, view = [], None
    # Only to a screen the game uses: otherwise the receipt alone answers.
    usable = {"list": "sheet_list", "sheet": "sheet_view", "edit": "sheet_edit"}
    for target in targets:
        key, _, number = target.partition(":")
        if key not in usable or not _uses(usable[key]):
            continue
        if key == "list":
            text, view = draw(it, key="list")
        elif number.isdecimal():
            text, view = draw(it, int(number), "page" if key == "sheet" else key,
                               editor_index if key == "edit" else 0)
        else:
            continue
        lines.append(text)
    return "\n".join(lines), view


async def start(it, name, variant, *, limit, data=None, confirm=None, asked=None, form_id=None, attach_report=False,
                share=False):
    """Open a sheet with the supplied initial values and collection limit."""
    action = Action("start", data=dict(name=name, variant=variant, limit=limit, **({"values": data} if data else {})))
    write = partial(contracts.start_sheet, name=name, variant=variant, limit=limit)
    ask = _ask(it, {"do": "start", "character": None, "name": name, "variant": variant, "limit": limit,
                    **({"data": data} if data else {})}, asked=asked, attach_report=attach_report)
    return await perform(it, action, write, redraw=None if share else redraw,
                         after=open_build.start_steps if share else None, confirm=confirm, ask=ask, form_id=form_id,
                         preview=lambda ctx: action_preview.preview_input(ctx, write, Expect()))


async def copy(it, character, name, *, limit, confirm=None, asked=None):
    """Give the copy a new name and open its own page; a question first is stored, as for start."""
    action = Action("copy", character, data=dict(name=name, limit=limit))
    write = partial(contracts.copy_sheet, name=name, limit=limit)
    ask = _ask(it, {"do": "copy", "character": character, "name": name, "limit": limit}, asked=asked)
    return await perform(it, action, write, redraw=redraw, confirm=confirm, ask=ask,
                         preview=lambda ctx: action_preview.preview_input(ctx, write, Expect()))


def finished(it, result, *, character):
    text, view = redraw(it, result, character=character)
    if (result.status == "done" and not builds.current.get() and launch.current().uses("step_entry")
            and launch.current().commands.campaign_screen):
        from engine.discord import join_offer
        return join_offer.attach(it, character, text, view)
    return text, view


async def finish(it, character, *, confirm=None, index=None, asked=None, revision=None):
    """The game rechecks completion, including any reasons to ask first."""
    return await perform(it, Action("finish", character), contracts.finish_sheet, confirm=confirm,
                         expect=Expect.sheet(character, revision) if revision is not None else Expect(),
                         preview=_finish_terms, redraw=partial(finished, character=character),
                         ask=_ask(it, {"do": "finish", "character": character, "page": index}, asked=asked))


def _delete(call, *, it):
    if launch.current().delete_sheet:
        return contracts.delete_sheet(call)
    if launch.current().sheet_entries:
        from engine.discord import sheet_list
        lang = get_language(call.tx, call.actor, getattr(it, "locale", None))
        if not sheet_list.allows_delete(call.tx, _viewing(call.tx, it, None, lang), call.character):
            return Outcome("refused", why="unavailable")
    if launch.current().delete_refusal and (why := contracts._read("delete_refusal", call.tx, call.character)):
        raise authority.Cancel(Outcome("refused", why))
    work = None
    if launch.current().housekeeping:
        work = housekeeping.retirement(call.tx, call.character, call.actor, call.now, deleting=True)
        if work.blocks:
            raise authority.Cancel(Outcome("refused", work.blocks[0]))
    if call.confirmed is None:
        name, = _owned(call.tx, Viewer(call.actor, call.character))
        prompt = Msg("sheets_delete_ask", name=display_name(name, markdown=True), id=call.character)
        shown = {"name": name}
        if work:
            prompt = work.terms(prompt, shown, deleting=True)
        return Outcome("needs", need=Need(("delete",), prompt, shown))
    posts = housekeeping.settle_archive(call.tx, call.character, call.actor, work,
                                        deleting=True, call=call) if work else ()
    result = contracts.forget_sheet(call)
    refresh = tuple(c.refresh for c in work.shared if c.refresh) if work else ()
    return replace(result, announcements=posts + result.announcements, retired_posts=refresh)


async def delete(it, character, *, confirm=None, index=None, asked=None, listing=None):
    """Only a confirmed request can reach the cleanup contract."""
    write = partial(_delete, it=it)

    async def after(interaction, result):
        if launch.current().housekeeping:
            from engine.discord import transfer
            await transfer.retired(interaction, character, "deleted", posts=result.retired_posts)

    def terms(context):
        return action_preview.preview_input(context, write, Expect())

    data = {"do": "delete", "character": character, "page": index}
    if listing is not None:
        data["listing"] = listing
    return await perform(it, Action("delete", character), write, confirm=confirm, preview=terms,
                         redraw=partial(redraw, removed=True), after=after,
                         ask=_ask(it, data, danger=True, asked=asked))


async def change(it, change, *, revision=None, token="", confirm=None, screen=None, command=False, asked=None,
                 form_id=None, campaign=None, announce=True, attach_report=False, editor_page=None,
                 origin_step=None, destination=None):
    """Submit typed fields together at the opening revision. A section returns to its own place."""
    if token and screen and asked is None:
        change = replace(change, data=dict(change.data, guild=getattr(it, "guild_id", None)))
    write = partial(contracts.make_change, change=change)
    character = change.target
    if change.kind in ("finish", "delete", "start", "copy"):
        raise ValueError("Reserved sheet action")
    if change.kind in registry.sheet_changes(it.client) and (change.fields or change.data or change.reason or revision is not None):
        raise ValueError("A registered change takes only a character")
    expect = Expect() if revision is None else Expect.sheet(character, revision, token)

    def quote(call):
        result = write(call)
        # Preserve the writer's private refusal when there are no replacement terms.
        if result.status == "refused" and isinstance(result.why, Msg):
            raise authority.Cancel(Outcome("refused", result.why, redraw=result.redraw))
        return result

    def terms(context):
        current = Expect() if revision is None else Expect.sheet(
            character, contracts.screen_revision(context.sheet, token), token)
        if change.kind == "step" and current != expect:
            raise authority.Cancel(Outcome("refused", why="out_of_date"))
        # A section row may now identify a different item. Do not offer new terms for that position.
        if token and current != expect:
            if change.kind == "remove" and screen:
                raise authority.Cancel(Outcome("refused", why="remove_changed"))
            return None
        return action_preview.preview_input(context, quote, current)

    again = (None if command else partial(_redraw_rows, character=character, screen=screen, opened=revision) if screen
             else partial(redraw, character=character))
    if asked:
        origin_step = asked.terms.get("origin_step")
        destination = asked.terms.get("destination")
        editor_page = asked.terms.get("editor_page")
    if origin_step:
        from engine.discord import steps
        from engine.table.steps import Target
        at = steps.Place(character, **origin_step)
        after = Target(**destination) if destination else None

        def again(ctx, result):
            return steps._screen(ctx, at, after=after, saved=result.status in ("done", "replayed"))

    if change.kind == "step" and change.data.get("control") == "finish":
        again = partial(finished, character=character)
    saved = dict(asdict(change), character=character)
    del saved["target"]
    route = {}
    if origin_step:
        route.update(origin_step=origin_step, destination=destination)
    if editor_page is not None:
        route.update(editor_page=editor_page)
    ask = _ask(it, {**route, "do": "change", "character": character, "change": saved, "revision": revision,
                    **({"campaign": campaign} if campaign is not None else {}),
                    **({"token": token} if token else {}),
                    "screen": {k: v for k, v in screen._asdict().items()
                               if k not in ("editor", "origin", "defer_private", "compact") or v} if screen else None,
                    "command": command}, danger=change.kind == "remove", asked=asked, attach_report=attach_report)
    return await perform(it, change.action(), write, expect=expect, preview=terms, confirm=confirm, redraw=again,
                         campaign=campaign, announce=announce, ask=ask, form_id=form_id, defer_private=bool(screen and screen.defer_private))


class _RowGone(LookupError):
    pass


class SheetForm(announcer.Modal):
    LABELS = True
    capture_submission = capture

    def __init__(self, tx, it, viewer, form, index, lang, *, row=None, place=None, initial=None, fresh=False):
        super().__init__(title=limits.fit(_name(tx, viewer, "form", form.key, lang), limits.FORM_TITLE, separators=()),
                         timeout=900)
        self.owner_id, self.channel = builds.owner(it.user.id), it.channel_id
        self.character = viewer.character
        self.editor_page = index
        self.form_key = form.key
        self.prefilled = initial is not None
        self.screen = place
        keys = form.box or tuple(field.key for field in form.fields)
        values = contracts.read_values(tx, self.character, keys, viewer, "private", "edit", token=form.token)
        self.token = form.token
        self.revision = values.revision
        by_row = {(v.key, v.row): v for v in values.items}
        definitions = {item.key: item for item in contracts.value_list()}
        self.inputs = []
        self.box = None
        # A custom editor owns its section forms and their recovery addresses.
        self.keep_draft = bool(form.box) or not launch.current().sheet_editor
        self.row = row
        self.originals = {}
        if form.box:
            labels = {k: _name(tx, viewer, "value", k, lang) for k in keys}
            stored = {v.key: v for v in values.items if v.key in labels and v.row is None and "set" in v.ops}
            if stored.keys() != labels.keys():
                raise _RowGone(row)
            self.box = sheet_fields.Box(self, labels, stored, lang, initial, fresh=fresh)
            screen_tags.tag(self, "jform", self.character, f"{self.owner_id}.{index}", ctx=it,
                            marker=sheet_fields.box_marker(form.key))
            return
        for field in form.fields:
            if row is not None and field.row is None:
                field = replace(field, row=row)  # a section's Edit binds every field to the selected row
            if (field.key, field.row) not in by_row:
                raise _RowGone(row)
            value = by_row[field.key, field.row]
            title = _name(tx, viewer, "value", field.key, lang)
            entry = definitions[field.key].entry
            entry = "signed" if entry == "signed" else field.style
            notice = localize(values.edit_notice, lang) if not self.inputs else ""
            hint = field.what_blank_does or (value.blank.text if value.blank else "")
            description = "\n".join(filter(None, (notice, localize(hint, lang))))
            default = value.now if entry == "signed" else value.stored
            control = add_field(self, replace(field, caption=title, style=entry,
                                placeholder=value.placeholder or field.placeholder,
                                initial=initial if self.prefilled and not self.inputs else default,
                                what_blank_does=description), lang)
            self.originals[field.key, field.row] = control.default or ""
            self.inputs.append((field, entry, control))
        if place and launch.current().sheet_editor:
            key = ("edit:" if row is not None else "add:") + form.key
            form_drafts.mark_inputs((control for _, _, control in self.inputs), key)
        screen = "sec" if place and form.token else "rows" if place else "form"
        tag(self, it, screen, self.character, index, place, opened=self.revision if screen == "sec" else None,
            marker=sheet_fields.box_marker(form.key) if self.keep_draft else "")

    retry_view = Controls

    def tag_retry(self, it, view):
        tag(view, it, "rows" if self.screen else "edit", self.character, self.editor_page, self.screen,
            marker=sheet_fields.box_marker(self.form_key))

    def current(self, it, previous):
        if self.screen:
            return draw(it, self.character, "rows", place=self.screen, opened=self.revision)
        return draw(it, self.character, "page" if previous else "edit", self.editor_page)

    async def retry(self, it, draft):
        await edit(it, self.character, self.form_key, index=self.editor_page, expected=self.revision,
                   row=self.row, place=self.screen, initial=draft.values[0] if self.box else None, retry=draft)

    async def interaction_check(self, interaction):
        capture(self, interaction)
        return await allowed(interaction, self.owner_id, self.channel)

    async def on_submit(self, interaction):
        if not await allowed(interaction, self.owner_id, self.channel):
            return
        fields = []
        draft = delivery.record(interaction).draft
        if self.box:
            if await draft.consumed(interaction):
                return
            fields, errors = self.box.edits(draft.values[0])
            if errors:
                return await draft.blocked(interaction, errors)
        for field, entry, control in self.inputs:
            raw = submitted(interaction, control)
            if raw == self.originals[field.key, field.row] and not (self.prefilled and field is self.inputs[0][0]):
                continue
            fields.append(operation(field, entry, raw))
        form_id = controls.bare(self.custom_id) if self.keep_draft or not self.screen else None
        if not fields:
            if self.screen:
                return await show(interaction, self.character, key="rows", place=self.screen, opened=self.revision)
            # Even a retry with all defaults restored can be a consumed form.
            with get_conn(interaction.client.db_path) as tx:
                saved = receipts.editor_saved(tx, interaction.id, form_id)
            if saved:
                return await present(interaction, saved, self.character, redraw=partial(redraw, character=self.character))
            return await show(interaction, self.character)
        data = {"form": self.form_key}
        for field, _, control in self.inputs:
            if field.original:
                data[field.key] = self.originals[field.key, field.row]
        edits = contracts.Change("edit", self.character, tuple(fields), "", data)
        return await change(interaction, edits, revision=self.revision, token=self.token, screen=self.screen,
                            form_id=form_id, editor_page=None if self.screen else self.editor_page)

    async def on_error(self, interaction, error):
        await replies.reply_error(interaction, error, interaction.client.db_path)


async def edit(it, character, form_key, *, index=0, row=None, place=None, expected=None, initial=None, fresh=False, retry=None):
    """Open an available form with the stored values of its exact rows, or of the chosen section row."""
    viewer = Viewer(str(builds.owner(it.user.id, character)), character)
    modal = gone = None
    with get_conn(it.client.db_path) as conn, one_tx(conn, dry=True) as tx:
        lang = replies.language(conn, it)
        if _owned(tx, viewer):
            viewer = replace(viewer, lang=lang)
            state = contracts.creation_state(tx, character) if launch.current().creation_state else None
            for form in _forms(state, section=place is not None):
                if form.key == form_key or form_key in dict(form.replaces):
                    try:
                        modal = SheetForm(tx, it, viewer, form, index, lang, row=row, place=place,
                                          initial=initial, fresh=fresh)
                        if expected is not None and modal.revision != expected:
                            gone = render("action_changed", lang)
                    except _RowGone:
                        gone = render("action_gone", lang)
                    break
    if retry:
        old = retry.form
        if (gone or not modal or bool(modal.box) != bool(old.box) or modal.token != old.token
                or modal.box and modal.box.labels != old.box.labels
                or list(modal.originals) != list(old.originals)):
            return await retry.current(it, gone or render("action_changed", lang))
        if modal.box:
            modal.box.values = old.box.values
        else:
            # Compare the correction with the opening snapshot, never with the refused input.
            modal.originals, modal.prefilled = old.originals, old.prefilled
            for (_, _, control), text in zip(modal.inputs, retry.values, strict=True):
                control.default = text
    if gone and place and (row or initial is not None):
        text, view = draw(it, character, "rows", place=place._replace(row=0), opened=expected)
        if view is not None and not view.selection_changed:
            text = "\n".join(filter(None, (gone, text)))
        return await replies.private(it, text, view)
    if modal is None:
        return await replies.private(it, render("action_gone", lang))
    return await it.response.send_modal(modal)
