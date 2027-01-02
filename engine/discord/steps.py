"""One step at a time. Posted addresses restore navigation only."""
from __future__ import annotations

from contextlib import nullcontext
from functools import partial
from dataclasses import asdict, replace
import re

import discord

from engine import launch
from engine.discord import (
    announcer, delivery, form_drafts, interactions, picker, pick_listing, replies, screen_tags, sheet_fields, sheets,
    sheet_viewer,
)
from engine.discord import step_layout, step_place, step_preview, step_ticks
from engine.discord.step_place import Place, _admit, _checked, _fresh, _owner, tag as _tag
from engine.game import resolve
from engine.storage import builds
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import contracts, steps
from engine.table.records import Expect
from engine.text import limits
from engine.text.i18n import localize, render
from engine.text.post_text import display_name


def starts(it, view, lang, config):
    """Add starts without replacing the list's own navigation IDs."""
    _, _, _, guided, ordinary = config
    for key, label in (("guided", guided), ("ordinary", ordinary)):
        title = render(label, lang)
        button = view.add(title, partial(begin, key=key, config=config, lang=lang))
        view.form_buttons[key] = button
        screen_tags.tag_item(button, "jbegin", detail=str(it.user.id), ctx=it)
    return view


async def begin(it, *, key, config, lang, share=False):
    variant, limit, caption, guided, ordinary = config
    if limit is None:
        limit = launch.current().live_sheet_limit
    if isinstance(caption, tuple):
        caption = caption[0 if key == "guided" else 1]
    title = render(guided if key == "guided" else ordinary, lang)
    await it.response.send_modal(sheet_fields.Name(it, title, render(caption, lang), variant, limit, key, share=share))


async def expired_start(it, custom):
    m = re.fullmatch(r"screen:jbegin:(\d+):0:(\d+):[a-f0-9]+", custom)
    if not m:
        return await replies.refuse(it, "gone", it.client.db_path)
    if await sheet_viewer.allowed(it, int(m[2]), int(m[1])):
        lang = replies.language(it.client.db_path, it)
        _, view = sheets.draw(it, key="list")
        hint_open = "" if view else render("steps_open", lang)
        if it.type is discord.InteractionType.modal_submit and screen_tags.marked(custom, "f"):
            with get_conn(it.client.db_path) as tx:
                saved = form_drafts.saved(tx, it, custom)
            return await form_drafts.expired(it, hint_open, view, saved_before=saved)
        hint = "sheets_unsaved" if it.type is discord.InteractionType.modal_submit else "old_screen"
        await replies.private(it, "\n".join(filter(None, (render(hint, lang), hint_open))), view)


class Frame(step_layout.StepItems, step_layout.StepControls):
    """Collect host and step controls before attaching the visible page and its callbacks."""
    def __init__(self, it):
        self._pending = []
        self.kinds = {}
        super().__init__(it)

    def arrange(self, go, lang, unfinished):
        def prepare(visible, window):
            if window != self.place.window:
                self.notice = "action_gone"
                self.place = self.place._replace(window=window)
            step_layout.colours(visible, self.kinds, unfinished, fallback=True)
            if self.selection:
                self.selection.bind(visible)

        _, info, _ = self.place_items(self.place, go, lang, prepare=prepare)
        return info


def draw(tx, it, character, at=None, *, saved=False, after=None, proposal=None, leaving=False, menu_page=0, ticks=()):
    """In one snapshot, read the summary, missing work, panel and revision together."""
    revision = at.revision if at else None
    at = at or Place(character)
    subject = delivery.record(it).sheet
    if subject is None and not builds.current.get():
        # Initial sheet draw, with no component or form to admit.
        subject = delivery.SheetPress(str(it.user.id), str(it.channel_id), character, at.revision)
    if not subject or at.character != character:
        raise builds.Expired
    subject.check(it, character, revision)
    with one_tx(tx, dry=True) as snapshot:
        owner = _owner(snapshot, character)
        if subject.sharing:
            subject.sharing.check(snapshot)
        if not owner or subject.owner != str(owner[0]):
            return None
        order = steps.ordered(snapshot, character)
        if not order:
            return None
        return _frame(snapshot, it, at, owner, order, saved, replies.language(tx, it), after, proposal, leaving, menu_page, ticks)


def _frame(tx, it, at, owner, order, saved, lang, after, proposal, leaving, menu_page, ticks):
    name = display_name(owner[1], markdown=True)
    keys = [s.key for s in order]
    display = sorted(order, key=lambda s: s.position)
    origin = at
    changed = ticks and at.revision != owner[2]
    if changed:
        at = at._replace(revision=owner[2])  # stay here and let tick_menu.read explain the replacement
    at, notice = step_place.locate(tx, at, order, display, owner[2], saved, after)
    if at.editor:
        return EditorLink(at, it.channel_id)
    view = Frame(it)
    view.notice = notice
    view.leaving = bool(leaving)
    view.place = at
    review = render("steps_review", lang)
    back = render("history_back", lang)
    lines = []
    needed = []
    unfinished = False
    session = proposal if origin == at else None
    panel = session.panel if session and session.live else steps.panel(tx, at.character, at.step, at.detail)
    commands = launch.current().commands
    step_layout.validate(panel, at, commands, lang)
    view.boxes = [c for c in panel.actions() if c.fields and c.fields[0].ordered and not c.disabled] if panel else []
    maximum = step_layout.last_page(at, panel, display)
    if at.page > maximum:
        if not saved:
            view.notice = "action_gone"
        at = view.place = at._replace(page=maximum)
    pending = panel.preview.pending if panel and panel.preview else None
    if pending:
        if not at.code or (isinstance(pending.value, str) and not session):
            raise ValueError("Use present on a coded step for live values")
        if isinstance(pending.value, steps.Question) and pending.value != at.detail:
            raise ValueError("The preview must match the addressed question")
        session = session or Proposal(panel)

    selection = None
    if panel and panel.groups():
        if at.step == "review" or "step_ticks" not in launch.current().operations:
            raise ValueError("Tick groups need the step_ticks operation on an ordinary step")
        selection = step_ticks.Selection(tx, at, panel, lang, order[keys.index(at.step)].title, *ticks)
    view.selection = selection

    def go(label, destination, key, disabled=False, row=4):
        callback = partial(navigate, at=at, destination=destination, key=key, previous=selection)
        view.add(label, callback, row=row, disabled=disabled)
        if key == "next":
            view.kinds[view.children[-1]] = "next"
        if selection:
            selection.handled.add(view.children[-1])

    def action(label, key, disabled, row):
        view.add(label, partial(host_action, at=at, key=key, session=session, disabled=disabled),
                 disabled=disabled, row=row)

    if at.step == "review":
        lines.append(f"**{name} · {review}**")
        lines.extend(step_layout.review(tx, at, display, panel.findings if panel else None, go, action, lang))
        previous = next((s.key for s in reversed(order) if s.available), "")
        go(back, Place(at.character, step=previous), "back", not previous)
        if panel is None and launch.current().uses("step_finish"):
            view.add(render("sheets_finish", lang), partial(finish, at=at), row=4,
                     disabled=any(s.missing for s in order), style=discord.ButtonStyle.success)
    else:
        i = keys.index(at.step)
        step = order[i]
        number = display.index(step)
        stage = step.stage or (number+1, len(order))
        title = localize(step.title, lang)
        heading = step_layout.heading(name, title, *stage, lang) if step.numbered else f"{name} · {title}"
        lines.append(f"**{heading}**")
        lines.append("" if selection else localize(step.summary, lang))
        needed = [localize(m, lang) for m in step.missing]
        unfinished = bool(needed or step.resume or pending or selection and selection.dirty)
        route = [s.key for s in order if s.available or s.key == at.step] + ["review"]
        previous, following = step_layout.neighbours(route, at.step)
        page = number//10 if at.review_page is None else at.review_page
        parent = Place(at.character, step="review" if at.fixing else previous, page=page if at.fixing else 0)
        if panel and panel.parent and (at.detail or not at.fixing):
            parent = at.route(panel.parent)
        elif at.detail:
            parent = at._replace(detail="", page=0, window=0)
        if pending:
            if not parent.step:
                parent = at._replace(detail="", page=0, window=0)
            lines.extend(session.draw(view, panel, at, parent, back, lang, leaving))
        else:
            if selection:
                selection.button(view, panel, lang, partial(take, at=at))
            go(back, parent, "back", not (previous or at.detail or at.fixing or panel and panel.parent))
            if at.fixing:
                following = next((s.key for s in order if s.available and s.missing and s != step), "")
            elif step.missing and i+1 < len(order):
                following = order[i+1].key
            if following:
                title = review if following == "review" else localize(order[keys.index(following)].title, lang)
                go(render("steps_next_to", lang, title=title), Place(at.character, step=following), "next",
                   bool(step.missing or selection and selection.dirty))
            go(review, at.route(steps.Target("review")), "review")
    if at.step == "review" and not pending and launch.current().uses("step_delete"):
        view.add(render("sheets_delete", lang), partial(discard, at=at), row=4)
    if panel:
        if page := panel.page:
            lines.extend(step_layout.page_lines(page, lang))
        for control in (panel.controls if pending else panel.actions()):
            kind = step_layout.kind(panel, control, launch.current())
            completion = control is panel.finish and panel.findings is not None and at.step == "review"
            row = 4 if completion else None
            if control is panel.finish and not completion and (at.step != "review" or any(s.missing for s in order)):
                control = steps.Control(control.key, control.label, disabled=True)
            label = localize(control.label, lang)
            if control.picker:
                source = picker.FromStep(control.picker, EditorLink(at, it.channel_id))
                view.add(label, partial(open_list, at=at, source=source), disabled=control.disabled, row=row)
            elif control.host:
                action(label, control.key, control.disabled, row)
            elif control.to or control.detail is not None:
                target = control.to or steps.Target(at.step, control.detail)
                issue = step_place.problem(tx, at.character, order, target)
                if issue:
                    lines.append(label+" · "+step_layout.message(issue, lang))
                go(label, at.route(target), control.key, control.disabled or bool(issue), row=row)
            elif control.many:
                selection.menus(view, control, label, partial(retick, at=at))
                continue
            elif len(control.fields) > limits.FORM_FIELDS:
                sheet_fields.field_menu(view, control, label, lang,
                                        partial(press, at=at, key=control.key, control=control))
                continue
            elif control.choices:
                pick = partial(choose, at=at, key=control.key, after=control.after)
                if len(control.choices) <= limits.OPTIONS:
                    menu = view.choose_keys([(e.key, e.label, e.line) for e in control.choices], "", label, pick)
                    menu.disabled = control.disabled
                else:
                    rows, spot = pick_listing.listing(view, contracts.Picks(control.choices), picker.Spot(page=at.page),
                                              lang, title=label, move=partial(turn, at=at), search=None, pick=pick,
                                              disabled=control.disabled, choose_line=False)
                    if at.code and spot.page != at.page:
                        view.notice = "action_gone"
                        view.place = at._replace(page=spot.page)
                    lines.extend(rows)
                continue
            else:
                origin = delivery.record(it).continuation
                completed = (saved and not unfinished and kind == "commit"
                             and origin is not None and origin.action == label)
                button = view.add(label, partial(press, at=at, key=control.key, control=control), row=row,
                                  disabled=control.disabled or completed)
                if control.fields:
                    view.form_buttons[control.key] = button
            # A commit awaiting confirmation can have all its inputs without being saved yet.
            if kind == "commit" and control.confirm and not control.disabled:
                unfinished = True
            view.kinds[view.children[-1]] = kind
    if selection:
        lines.extend(selection.lines)
        # The game's saved progress can contradict the live counts before Take.
        needed = [] if selection.dirty else [m for m in needed if m not in selection.lines]
    if host := commands.step_host:
        start = len(view.children)
        resolve(host)(it, view, panel, lang)
        if pending:
            for item in view.children[start:]:
                if not isinstance(item, discord.ui.Button) or not session.live or item.url:
                    raise ValueError("Bound Preview step_host exits require live buttons. Use Control.host for actions")
                item.callback = partial(session.exit, at=at, callback=item.callback)
    if not pending:
        jump = partial(navigate, at=at, key="jump", previous=selection)
        step_layout.step_menu(view, display, panel, jump, lang, menu_page)
        if selection:
            selection.handled.update(item for item in view.children if item.row == 3)
    else:
        def go(title, destination, key, disabled, row):
            view.add(title, partial(session.turn, at=at, destination=destination, leaving=leaving),
                     row=row, disabled=disabled)
    lines.append(view.arrange(go, lang, unfinished))
    if needed:
        labels = {b.label for b in view.children if isinstance(b, discord.ui.Button)}
        lines[2:2] = [render("steps_needed", lang, what=m) for m in needed if m not in labels]
    if view.notice:
        lines.insert(0, step_layout.message(view.notice, lang))
    if panel and panel.hint:
        lines.append(panel.hint)
    tag = view.place._replace(live=bool(pending and session.live))
    marker = "d" if selection and selection.dirty else ""
    return "\n".join(localize(line, lang) for line in lines if line), _tag(view, it, tag, marker=marker)


class Proposal(step_preview.Claim):
    """One claim shared by every copy of a preview and its leave prompt in this live journey."""
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.pending = panel.preview.pending
        self.live = isinstance(self.pending.value, str)

    def draw(self, view, panel, at, parent, back, lang, leaving):
        preview = panel.preview
        cancel = None
        if choice := preview.cancel:
            destination = at.route(choice.to) if choice.to else at._replace(detail=choice.detail or "", page=0, window=0)
            cancel = partial(self.abandon, at=at, destination=destination)
        return step_preview.strip(
            view, preview, lang, save=partial(self.accept, at=at), edit=partial(self.revise, at=at),
            cancel=cancel, back=back, turn=partial(self.turn, at=at, destination=at),
            leave=partial(self.abandon if self.live else self.turn, at=at, destination=parent, leaving=False),
            discard=partial(self.abandon, at=at, destination=parent, leaving=leaving),
            stale=self.pending.revision != at.revision, leaving=leaving)

    def problem(self, it, at):
        if issue := self.refusal:
            return issue
        if not _fresh(it, at):
            return "steps_stale"
        if self.live:
            return ""
        with get_conn(it.client.db_path) as tx, one_tx(tx, dry=True) as snapshot:
            issue = step_place.problem(snapshot, at.character, steps.ordered(snapshot, at.character),
                                       steps.Target(at.step, at.detail, at.page))
            if issue:
                return issue
            current = steps.panel(snapshot, at.character, at.step, at.detail)
            if not current or current.preview != self.panel.preview:
                return "action_changed"
        return ""

    async def refuse(self, it, at, issue):
        if issue == "steps_stale":
            return await _stale(it, at)
        await replies.private(it, step_layout.message(issue, replies.presser_language(it.client.db_path, it)))

    async def turn(self, it, *, at, destination, leaving):
        if issue := self.problem(it, at):
            return await self.refuse(it, at, issue)
        await navigate(it, at=at, destination=destination, key="preview",
                       proposal=self if destination.step == at.step and destination.detail == at.detail else None,
                       leaving=leaving)

    async def accept(self, it, *, at):
        if issue := self.problem(it, at):
            return await self.refuse(it, at, issue)
        preview = self.panel.preview
        if preview.reason or at.revision != self.pending.revision:
            return await self.refuse(it, at, "action_changed")
        await self.settle(it, at, preview.save.key, preview.save.after, False)

    async def settle(self, it, at, key, after, withdraw):
        with self.claiming():
            result = await change_step(it, at, key, after=after, pending=self.pending, withdraw=withdraw)
            if result and result.status in ("done", "replayed"):
                self.finish(cancelled=withdraw)

    async def exit(self, it, *, at, callback):
        if self.panel.preview.dirty:
            return await self.turn(it, at=at, destination=at, leaving=callback)
        await self.abandon(it, at=at, destination=at, leaving=callback)

    async def abandon(self, it, *, at, destination, leaving=False):
        if issue := self.problem(it, at):
            return await self.refuse(it, at, issue)
        preview = self.panel.preview
        if self.live:
            with self.claiming("action_already_cancelled"):
                if callable(leaving):
                    await leaving(it)
                elif preview.exit:
                    await resolve(launch.current().commands.step_action)(it, at, preview.exit, self.pending)
                else:
                    sent = await navigate(it, at=at, destination=destination, key="cancel")
                    if sent is not None:
                        self.finish(cancelled=True)
                    return
                if delivery.seen(it):
                    self.finish(cancelled=True)
            return
        after = destination.editor or steps.Target(destination.step, destination.detail, destination.page)
        await self.settle(it, at, preview.cancel.key if preview.cancel else "discard", after, True)

    async def revise(self, it, *, at):
        if issue := self.problem(it, at):
            return await self.refuse(it, at, issue)
        if self.panel.preview.edit.disabled or at.revision != self.pending.revision:
            return await self.refuse(it, at, "action_changed")
        await resolve(launch.current().commands.step_edit_preview)(it, at, self.pending)


async def host_action(it, *, at, key, session, disabled):
    """No defer here. A checked action can answer first with the host's form."""
    if disabled:
        return await replies.refuse(it, "gone", it.client.db_path)
    if session and (issue := session.problem(it, at)):
        return await session.refuse(it, at, issue)
    if not _fresh(it, at):
        return await _stale(it, at)
    if not session:
        with get_conn(it.client.db_path) as tx, one_tx(tx, dry=True) as snapshot:
            order = steps.ordered(snapshot, at.character)
            issue = step_place.problem(snapshot, at.character, order, steps.Target(at.step, at.detail, at.page))
            panel = None if issue else steps.panel(snapshot, at.character, at.step, at.detail)
            active = panel and (any(c.host and c.key == key and not c.disabled for c in panel.actions())
                                or any(f.action and f.key == key and not f.disabled for f in panel.findings or ()))
        if not active:
            return await replies.refuse(it, "changed", it.client.db_path)
    await resolve(launch.current().commands.step_action)(it, at, key, session.pending if session else None)


async def present(it, at, panel):
    """Show a host's live proposal from a checked place. Only the callback retains it."""
    if not at.code and at.step != "review":
        raise ValueError("Preview needs a coded step")
    if not panel.preview or not panel.preview.pending or not isinstance(panel.preview.pending.value, str):
        raise ValueError("Expected a live preview")
    if not await _admit(it, at, it.channel_id):
        return
    await _show(it, at, proposal=Proposal(panel))


async def open_list(it, *, at, source):
    if not _fresh(it, at):
        return await _stale(it, at)
    await picker.open_host(it, at.character, source)


async def show(it, character):
    """Explicit entry on a fixed sheet. The game's order selects the resume point."""
    if not launch.current().uses("steps"):
        return await replies.refuse(it, "gone", it.client.db_path)
    subject = delivery.record(it).sheet
    at = Place(character, subject.revision if subject and subject.sharing else -1)
    if await _admit(it, at, it.channel_id):
        await _show(it, at)


async def _show(it, at, notice=None, *, proposal=None):
    """Serialize the draw and edit of a host message. Fresh replies have no shared target."""
    edit = delivery.record(it).build or replies.on_private_screen(it)
    async with replies.host_lock(it) if edit else nullcontext():
        text, view = _screen(it, at, proposal=proposal)
        failed = getattr(view, "notice", None)
        if notice and at.code is not None and not isinstance(view, Frame):
            failed = True
            text = render("action_gone", replies.language(it.client.db_path, it))+"\n"+text
        # Issued uncoded screens keep their original stale or completed-sheet recovery wording.
        legacy = at.code is None and failed == "steps_stale"
        if notice == "ticks_return" and getattr(view, "selection", None):
            notice = "ticks_reopen"  # earlier step posts and the picker shared marker b
        if notice and (not failed or legacy or notice in ("preview_lost", "ticks_return", "ticks_reopen", "sheets_unsaved")):
            text = render(notice, replies.language(it.client.db_path, it)) + "\n" + text
        if failed and at.code is not None:
            return await replies.private(it, text, view)
        await replies.screen(it, text, view)


class EditorLink:
    """Hand the host a fixed subject and a reusable, restartable return button."""
    def __init__(self, at, channel):
        self.target = at.editor
        self.at, self.channel_id = at._replace(editor=None), channel

    def renew(self, revision):
        """Only the result of this editor's own committed save may advance the return."""
        if type(revision) is not int or not self.at.revision < revision < 2**63:
            raise ValueError("EditorLink.renew needs the new committed revision")
        return EditorLink(self.at._replace(editor=self.target, revision=revision), self.channel_id)

    def tag(self, view, it, *, dirty=False, searched=False):
        marker = "a" if dirty and searched else "b" if dirty else "c" if searched else "e"
        return screen_tags.tag(view, "jstep", self.at.character, step_place.address(self.at), ctx=it, marker=marker)

    def attach(self, view, label):
        item = view.add(label, self.back)
        screen_tags.tag_item(item, "jstep", self.at.character, step_place.address(self.at), ctx=self)
        return item

    async def back(self, it):
        if not await _admit(it, self.at, self.channel_id):
            return
        await _show(it, self.at)


def _screen(it, at, **options):
    with get_conn(it.client.db_path) as tx:
        page = draw(tx, it, at.character, at, **options)
    if isinstance(page, EditorLink):
        return resolve(launch.current().commands.step_editor)(it, page)
    text, view = page or sheets.draw(it, at.character)
    if (drafts := options.get("ticks")) and (not getattr(view, "selection", None)
            or view.place.step != at.step or drafts[0].keys() != view.selection.drafts.keys()):
        text = render("ticks_stale", replies.language(it.client.db_path, it)) + "\n" + text
    return text, view


async def _stale(it, at):
    text, view = _screen(it, at)
    warning = render("steps_stale", replies.language(it.client.db_path, it))
    await replies.private(it, text if text.startswith(warning) else warning+"\n"+text, view)


async def navigate(it, *, at, destination, key, proposal=None, leaving=False, hint="", menu_page=0, previous=None):
    async with replies.host_lock(it):
        if not _fresh(it, at):
            if previous:
                return await retick(it, at=at, previous=previous)
            return await _stale(it, at)
        if proposal and proposal.closed:
            return await proposal.refuse(it, at, proposal.closed)
        ticks, hint = previous.route(at, destination, hint) if previous else ((), hint)
        text, view = _screen(it, destination._replace(revision=at.revision), proposal=proposal,
                             leaving=leaving, menu_page=menu_page, ticks=ticks)
        if hint:
            text = hint+"\n"+text
        if getattr(view, "notice", None) and at.code is not None:
            return await replies.private(it, text, view)
        return await replies.screen(it, text, view)


async def turn(it, there, *, at):
    await navigate(it, at=at, destination=at._replace(page=there.page), key="page")


async def _update(it):
    # Reserve the update before the writer or replies.in_place waits for the message.
    if not it.response.is_done():
        await it.response.defer()


async def discard(it, *, at):
    await _update(it)
    if not _fresh(it, at):
        return await _stale(it, at)
    await sheets.delete(it, at.character, index=0)


async def finish(it, *, at):
    await _update(it)
    if not _fresh(it, at):
        return await _stale(it, at)
    await sheets.finish(it, at.character, index=0, revision=at.revision)


async def press(it, keys=None, *, at, key, control):
    if keys is not None:
        control = sheet_fields.subset(control, keys)
        if not control:
            return await replies.refuse(it, "gone", it.client.db_path)
    if control.confirm:
        await _update(it)
        if control.finished_notice:
            with get_conn(it.client.db_path) as tx:
                row = _owner(tx, at.character)
                finished = (row and row[2] != at.revision and
                            contracts.creation_state(tx, at.character).next is None)
            if finished:
                text, view = sheets.draw(it, at.character)
                return await replies.private(it, control.finished_notice + "\n" + text, view)
        data = dict(step=at.step, detail=at.detail, control=key, choice="")
        change = contracts.Change("step", at.character, (), "", data)
        await sheets.change(it, change, revision=at.revision)
    elif control.fields:
        if not _fresh(it, at):
            return await _stale(it, at)
        await it.response.send_modal(Inputs(it, at, control))
    else:
        await change_step(it, at, key, after=control.after)


async def retick(it, change=None, *, at, previous, key=None):
    text, view = _screen(it, at, ticks=(previous.drafts, key, change))
    await replies.screen(it, text, view)


async def take(it, *, at, previous):
    if not _fresh(it, at):
        return await retick(it, at=at, previous=previous)
    if previous.disabled:
        return await previous.old(it)
    await change_step(it, at, "take", ticks=previous.values, after=steps.Target("stay"))


async def choose(it, value, *, at, key, after):
    await change_step(it, at, key, choice=value, after=after)


class Inputs(announcer.Modal):
    capture_submission = sheet_fields.capture
    async def check_build(self, it):
        return await _admit(it, self.at, self.channel)

    def __init__(self, it, at, control):
        lang = replies.language(it.client.db_path, it)
        super().__init__(title=limits.fit(localize(control.label, lang), 45))
        self.at, self.form_key, self.channel = at, control.key, it.channel_id
        self.control = control
        self.parts = [(f, sheet_fields.add_field(self, f, lang)) for f in control.fields]
        self.keep_draft = True
        self.marker = sheet_fields.box_marker(control.key)
        _tag(self, it, at, marker=self.marker)

    def retry_view(self, it):
        view = step_layout.StepControls(it)
        view.place = self.at
        return view

    def tag_retry(self, it, view):
        _tag(view, it, self.at, marker=self.marker)

    def current(self, it, previous):
        return _screen(it, self.at, saved=previous)

    async def retry(self, it, draft):
        if not _fresh(it, self.at):
            return await draft.current(it, render("steps_stale", replies.language(it.client.db_path, it)))
        fields = tuple(replace(f, initial=v) for (f, _), v in zip(self.parts, draft.values, strict=True))
        await it.response.send_modal(Inputs(it, self.at, replace(self.control, fields=fields)))

    async def interaction_check(self, interaction):
        self.capture_submission(interaction)
        return await _admit(interaction, self.at, self.channel)

    async def on_submit(self, interaction):
        values = tuple(sheet_fields.operation(f, f.style, sheet_fields.submitted(interaction, field).strip())
                       for f, field in self.parts)
        draft = delivery.record(interaction).draft
        if draft:
            if not await draft.validate(interaction):
                return
        await change_step(interaction, self.at, self.form_key, values, form_id=self.custom_id, after=self.control.after)


async def change_step(it, at, key, fields=(), choice="", form_id=None, after=None, pending=None, withdraw=False, ticks=None):
    subject = _checked(it, at)
    await _update(it)
    detail = at.detail
    if isinstance(detail, steps.Subpage):
        detail = dict(key=detail.key, first=detail.first, second=detail.second)
    elif isinstance(detail, steps.Question):
        detail = dict(question=detail.number)
    data = dict(step=at.step, detail=detail, control=key, choice=choice)
    if ticks is not None:
        data["ticks"] = ticks
    if pending:
        data["origin"] = pending.revision
        data["withdraw"] = withdraw
        if isinstance(pending.value, str):
            data["value"] = pending.value
        else:
            data["question"] = pending.value.number
    change = contracts.Change("step", subject.character, fields, "", data)
    # A form or menu can discover a warning only after the player answers.
    if isinstance(at.detail, str) and not pending:
        route = {k: v for k, v in at._asdict().items() if k not in ("character", "editor")}
        return await sheets.change(it, change, revision=subject.revision, form_id=form_id,
                                   origin_step=route, destination=asdict(after) if after else None)
    return await interactions.perform(
        it, change.action(), partial(contracts.make_change, change=change),
        expect=Expect.sheet(subject.character, subject.revision), announce=not withdraw, form_id=form_id,
        redraw=lambda ctx, result: _screen(ctx, at, after=after, saved=result.status in ("done", "replayed")))


async def restore(it, custom):
    result = step_place.parse(custom)
    if not result:
        return await replies.refuse(it, "gone", it.client.db_path)
    channel, at = result
    if await _admit(it, at, channel):
        if screen_tags.marked(custom, "f"):
            if it.type is discord.InteractionType.modal_submit and not at.live:
                await _update(it)
                with get_conn(it.client.db_path) as tx:
                    saved = form_drafts.saved(tx, it, custom)
                return await form_drafts.expired(it, *_screen(it, at, saved=saved), saved_before=saved)
            lang = replies.language(it.client.db_path, it)
            text, view = _screen(it, at)
            if getattr(view, "place", None) == at:
                if control := sheet_fields.fresh_control(view.boxes, custom, lang):
                    return await it.response.send_modal(Inputs(it, at, control))
            return await form_drafts.reopen_form(it, text, view, lang)
        await _update(it)
        notice = step_place.reopened(at, custom, it.type is discord.InteractionType.modal_submit)
        if it.type is discord.InteractionType.modal_submit and form_drafts.retry_key(it) == "search":
            lang = replies.language(it.client.db_path, it)
            text, view = _screen(it, at._replace(live=False))
            hint = render("form_search", lang)
            if notice == "ticks_return":
                hint = render(notice, lang).removeprefix(render("old_screen", lang)).strip()
            return await form_drafts.give_back(it, form_drafts.incoming(it), header=hint, screen=text,
                                               view=view, recovery=True, lang=lang)
        await _show(it, at._replace(live=False), notice)
