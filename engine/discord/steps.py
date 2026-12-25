"""One step at a time. Posted addresses restore navigation only."""
from __future__ import annotations

from contextlib import nullcontext
from functools import partial
import re
from typing import NamedTuple

import discord

from engine import launch
from engine.discord import announcer, delivery, interactions, picker, replies, screen_tags, sheet_fields, sheets
from engine.storage import builds
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience, contracts, steps
from engine.table.records import Expect
from engine.text import limits
from engine.text.i18n import localize, render
from engine.text.post_text import escape_markdown


def starts(it, view, lang, config):
    """Add starts without replacing the list's own navigation IDs."""
    variant, limit, caption, guided, ordinary = config
    for key, label in (("guided", guided), ("ordinary", ordinary)):
        title = render(label, lang)
        button = view.add(title, partial(begin, key=key, title=title, variant=variant, limit=limit,
                                         caption=render(caption, lang)))
        screen_tags.tag_item(button, "jbegin", detail=str(it.user.id), ctx=it)
    return view


async def begin(it, *, key, title, variant, limit, caption):
    await it.response.send_modal(Name(it, title, caption, variant, limit, key))


class Name(announcer.Modal):
    def __init__(self, it, title, caption, variant, limit, key):
        super().__init__(title=title)
        self.owner, self.channel = it.user.id, it.channel_id
        self.variant, self.limit, self.form_key = variant, limit, key
        self.name = self.add_text(caption, required=True, max_length=70)
        screen_tags.tag(self, "jbegin", detail=str(it.user.id), ctx=it)

    async def interaction_check(self, interaction):
        sheet_fields.capture(self, interaction)
        return await sheets._allowed(interaction, self.owner, self.channel)

    async def on_submit(self, interaction):
        name = sheet_fields.submitted(interaction, self.name)
        await _update(interaction)
        await sheets.start(interaction, name, self.variant, limit=self.limit, form_id=self.custom_id,
                           data={"guided": True} if self.form_key == "guided" else None)


async def expired_start(it, custom):
    m = re.fullmatch(r"screen:jbegin:(\d+):0:(\d+):[a-f0-9]+", custom)
    if not m:
        return await replies.refuse(it, "gone", it.client.db_path)
    if await sheets._allowed(it, int(m[2]), int(m[1])):
        lang = replies.language(it.client.db_path, it)
        hint = render("sheets_unsaved", lang)+" " if it.type is discord.InteractionType.modal_submit else ""
        await replies.private(it, hint+render("steps_open", lang))


class Place(NamedTuple):
    character: int
    revision: int = -1
    step: str = ""
    detail: str = ""
    fixing: bool = False
    page: int = 0


def _tag(view, it, place):
    detail = f"{place.step}.{place.detail}.{place.revision}.{int(place.fixing)}.{place.page}"
    if not screen_tags.fits("jstep", it.channel_id, place.character, detail):
        raise ValueError("Step address too long")
    return screen_tags.tag(view, "jstep", place.character, detail, ctx=it)


def _owner(tx, character):
    return tx.execute("SELECT owner,name,revision FROM characters WHERE character_id=?", (character,)).fetchone()


async def _admit(it, place, channel):
    if builds.current.get():
        _checked(it, place)
        return True
    with get_conn(it.client.db_path) as tx:
        row = _owner(tx, place.character)
    if not row:
        lang = replies.language(it.client.db_path, it)
        await replies.private(it, render("action_gone", lang)+" "+render("steps_open", lang))
        return False
    about = audience.About(channel=channel, owner=row[0], private=True)
    if not await replies.admit(it, audience.OWNER, about, channel=True):
        return False
    delivery.record(it).sheet = delivery.SheetPress(str(it.user.id), str(channel), place.character, place.revision)
    return True


def _checked(it, at):
    subject = delivery.record(it).sheet
    if subject is None:
        raise builds.Expired
    return subject.check(it, at.character, at.revision)


class Frame(sheets.Controls):
    async def check_build(self, it):
        return await _admit(it, self.place, self.channel)

    interaction_check = check_build


def draw(tx, it, character, at=None, *, saved=False):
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
        return _frame(snapshot, it, at, owner, order, saved, replies.language(tx, it))


def _frame(tx, it, at, owner, order, saved, lang):
    name = escape_markdown(owner[1])
    keys = [s.key for s in order]
    here = next((s.key for s in order if s.missing and s.available), "review")
    stale = at.revision not in (-1, owner[2]) and not saved
    if stale:
        at = Place(at.character)
    if saved:
        target = "review" if at.step == "review" else here
        page = at.page if target == at.step else 0
        if at.fixing and at.step in keys:
            index = keys.index(at.step)
            target = at.step if order[index].missing else "review"
            page = at.page if target == at.step else index//10
        at = Place(at.character, step=target, fixing=at.fixing and target != "review", page=page)
    if at.step != "review" and (at.step not in keys or not order[keys.index(at.step)].available):
        at = at._replace(step=here, detail="", page=0)
    at = at._replace(revision=owner[2])
    view = Frame(it)
    view.place = at
    review = render("steps_review", lang)
    back = render("history_back", lang)
    lines = [render("steps_stale", lang)] if stale else []
    panel = steps.panel(tx, at.character, at.step, at.detail)

    def go(label, destination, key, disabled=False, row=4):
        view.add(label, partial(navigate, at=at, destination=destination, key=key), row=row, disabled=disabled)

    if at.step == "review":
        lines.append(f"**{name} · {review}**")
        # Two rows for fixes, one for paging, one for host actions and one for navigation.
        start = min(at.page, (len(order)-1)//10)*10
        if len(order) > 10:
            go(render("sheets_previous", lang), at._replace(page=start//10-1), "previous", not start, row=2)
            go(render("sheets_next", lang), at._replace(page=start//10+1), "more", start+10 >= len(order), row=2)
        for i, step in enumerate(order[start:start+10], start):
            title = localize(step.title, lang)
            lines.append(f"{i+1}. **{title}** · {localize(step.summary, lang)}")
            lines.extend(localize(m, lang) for m in step.missing)
            go(render("steps_fix", lang, title=title), Place(at.character, step=step.key, fixing=True),
               "fix", not step.available, row=(i-start)//5)
        previous = next(s.key for s in reversed(order) if s.available)
        go(back, Place(at.character, step=previous), "back")
        if panel is None and launch.current().uses("step_finish"):
            view.add(render("sheets_finish", lang), partial(finish, at=at), row=4,
                     disabled=any(s.missing for s in order))
    else:
        i = keys.index(at.step)
        step = order[i]
        lines.append("**" + render("steps_head", lang, name=name, number=i+1, count=len(order),
                                    title=localize(step.title, lang)) + "**")
        lines.append(localize(step.summary, lang))
        lines.extend(render("steps_needed", lang, what=localize(m, lang)) for m in step.missing)
        previous = next((s.key for s in reversed(order[:i]) if s.available), "")
        following = next((s.key for s in order[i+1:] if s.available), "review")
        parent = Place(at.character, step="review" if at.fixing else previous, page=i//10 if at.fixing else 0)
        go(back, at._replace(detail="", page=0) if at.detail else parent,
           "back", not (previous or at.detail or at.fixing))
        if not at.fixing:
            caption = render("sheets_next", lang)
            if panel and any(len(a.choices) > limits.OPTIONS for a in panel.actions()):
                destination = localize(order[i+1].title, lang) if i+1 < len(order) else review
                caption += " · "+destination
            go(caption, Place(at.character, step=following), "next", bool(step.missing))
        go(review, Place(at.character, step="review"), "review")
    if launch.current().uses("step_delete"):
        view.add(render("sheets_delete", lang), partial(discard, at=at), row=4)
    if panel:
        if page := panel.page:
            lines.extend((page.title, *(f"{k} · {v}" for k, v in page.fields), *page.lines, page.footer))
        for control in panel.actions():
            if control is panel.finish and (at.step != "review" or any(s.missing for s in order)):
                control = steps.Control(control.key, control.label, disabled=True)
            label = localize(control.label, lang)
            if control.detail is not None:
                go(label, at._replace(detail=control.detail, page=0), control.key, control.disabled, row=None)
            elif control.choices:
                pick = partial(choose, at=at, key=control.key)
                if len(control.choices) <= limits.OPTIONS:
                    menu = view.choose_keys([(e.key, e.label, e.line) for e in control.choices], "", label, pick)
                    menu.disabled = control.disabled
                else:
                    rows, _ = picker.listing(view, contracts.Picks(control.choices), picker.Spot(page=at.page),
                                              lang, title=label, move=partial(turn, at=at), search=None, pick=pick,
                                              disabled=control.disabled, choose_line=False)
                    lines.extend(rows)
            else:
                view.add(label, partial(press, at=at, key=control.key, control=control), disabled=control.disabled)
    return "\n".join(localize(line, lang) for line in lines if line), _tag(view, it, at)


async def show(it, character):
    """Explicit entry on a fixed sheet. The game's order selects the resume point."""
    if not launch.current().uses("steps"):
        return await replies.refuse(it, "gone", it.client.db_path)
    subject = delivery.record(it).sheet
    at = Place(character, subject.revision if subject and subject.sharing else -1)
    if await _admit(it, at, it.channel_id):
        await _show(it, at)


async def _show(it, at, notice=None):
    """Serialize the draw and edit of a host message. Fresh replies have no shared target."""
    edit = delivery.record(it).build or replies.on_private_screen(it)
    async with replies.host_lock(it) if edit else nullcontext():
        text, view = _screen(it, at)
        if notice:
            text = render(notice, replies.language(it.client.db_path, it)) + "\n" + text
        await replies.screen(it, text, view)


def _screen(it, at, *, saved=False):
    with get_conn(it.client.db_path) as tx:
        page = draw(tx, it, at.character, at, saved=saved)
    return page or sheets._draw(it, at.character)


def _fresh(it, at):
    subject = _checked(it, at)
    with get_conn(it.client.db_path) as tx:
        row = _owner(tx, subject.character)
    return row and row[2] == subject.revision


async def _stale(it, at):
    text, view = _screen(it, at)
    warning = render("steps_stale", replies.language(it.client.db_path, it))
    await replies.private(it, text if text.startswith(warning) else warning+"\n"+text, view)


async def navigate(it, *, at, destination, key):
    async with replies.host_lock(it):
        if not _fresh(it, at):
            return await _stale(it, at)
        await replies.screen(it, *_screen(it, destination._replace(revision=at.revision)))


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


async def press(it, *, at, key, control):
    if control.fields:
        if not _fresh(it, at):
            return await _stale(it, at)
        await it.response.send_modal(Inputs(it, at, control))
    else:
        await save(it, at, key)


async def choose(it, value, *, at, key):
    await save(it, at, key, choice=value)


class Inputs(announcer.Modal):
    capture_submission = sheet_fields.capture

    async def check_build(self, it):
        return await _admit(it, self.at, self.channel)

    def __init__(self, it, at, control):
        lang = replies.language(it.client.db_path, it)
        super().__init__(title=limits.fit(localize(control.label, lang), 45))
        self.at, self.form_key, self.channel = at, control.key, it.channel_id
        self.parts = [(f, sheet_fields.add_field(self, f, lang)) for f in control.fields]
        _tag(self, it, at)

    async def interaction_check(self, interaction):
        self.capture_submission(interaction)
        return await _admit(interaction, self.at, self.channel)

    async def on_submit(self, interaction):
        values = tuple(sheet_fields.operation(f, f.style, sheet_fields.submitted(interaction, field).strip())
                       for f, field in self.parts)
        await save(interaction, self.at, self.form_key, values, form_id=self.custom_id)


async def save(it, at, key, fields=(), choice="", form_id=None):
    subject = _checked(it, at)
    await _update(it)
    change = contracts.Change("step", subject.character, fields, "",
                              dict(step=at.step, detail=at.detail, control=key, choice=choice))
    await interactions.perform(it, change.action(), partial(contracts.make_change, change=change),
                               expect=Expect.sheet(subject.character, subject.revision), announce=True, form_id=form_id,
                               redraw=lambda ctx, result: _screen(ctx, at, saved=result.status in ("done", "replayed")))


async def restore(it, custom):
    found = re.fullmatch(r"screen:jstep:(\d{1,20}):(\d{1,19}):(\w+)\.(\w*)\.(\d{1,19})\.([01])\.(\d+):[a-f0-9]+", custom)
    if not found or int(found[2]) >= 2**63:
        return await replies.refuse(it, "gone", it.client.db_path)
    at = Place(int(found[2]), int(found[5]), found[3], found[4], found[6] == "1", int(found[7]))
    if await _admit(it, at, int(found[1])):
        await _update(it)
        await _show(it, at, "sheets_unsaved" if it.type is discord.InteractionType.modal_submit else "sheets_again")
