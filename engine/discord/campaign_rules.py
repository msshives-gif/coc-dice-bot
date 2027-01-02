"""The GM Console's private rule draft. A recovered address can only read."""
from __future__ import annotations

from dataclasses import dataclass
from functools import partial
import re

import discord

from engine.discord import announcer, confirm, form_drafts, replies, screen_tags, tick_menu
from engine.discord.campaign_screen import screen
from engine.discord.post_views import announce
from engine.errors import CharacterError
from engine.launch import current
from engine.storage.connection import get_conn
from engine.table import audience, campaign_rules as model, pings, ticks, typed_box
from engine.table.console_text import mention
from engine.table.records import Action, Need
from engine.table.roster import primary_role, roster
from engine.text import limits
from engine.text.i18n import localize, render
from engine.text.post_text import escape_typed

PREFIX = "screen:jrules:"


def _address(ctx, version):
    return f"{int(ctx.owner_id):x}.{version:x}"


def entry(ctx, cid, row=None):
    button = discord.ui.Button(label=render("cr_button", ctx.lang), row=row)
    button.callback = partial(open_rules, ctx=ctx, cid=cid)
    return screen_tags.tag_item(button, "jrules", cid, _address(ctx, 0), ctx=ctx)


async def open_rules(it, *, ctx, cid):
    await show(it, ctx, cid)


async def restore(it, custom):
    ctx = screen().context(it.client.db_path, it)
    try:
        _, _, channel, campaign, detail, _ = custom.split(":")
        owner, version = (int(n, 16) for n in detail.split("."))
        cid = int(campaign)
        if not 0 < cid < 2**63 or owner != int(ctx.owner_id) or int(channel) != int(ctx.channel_id or 0):
            raise ValueError
    except ValueError:
        return await replies.refuse(it, "gone", ctx.db_path)
    if it.type == discord.InteractionType.modal_submit:
        await _return_numbers(it, ctx.lang, form_drafts.incoming(it), recovery=True,
                              header=render("form_again", ctx.lang, control=render("cr_numbers", ctx.lang)))
    return await show(it, ctx, cid, recovered=bool(version), fresh=True)


async def _return_numbers(it, lang, values, **options):
    return await form_drafts.give_back(it, values, reopen=False, lang=lang,
                                       labels=[render("cr_line", lang)], **options)


def _number_text(numbers, values, lang):
    return typed_box.lines(((s.label(lang), values[s.key]) for s in numbers), lang=lang)


@dataclass(frozen=True)
class NumberInput:
    text: str
    version: int
    defaults: dict

    def read(self, switches, values, lang, *, include_hidden=False):
        names = {s.key: s.label(lang) for s in switches.values()}
        hidden = () if include_hidden else {s.key for s in switches.values() if not s.shown(values)}
        return typed_box.read(self.text, names, largest=max(s.high for s in switches.values()),
                              accepts=lambda key, value: switches[key].accepts(value), inactive=hidden)

    def edits(self, reading):
        return {k: v for k, v in reading.entries.items() if v != self.defaults.get(k)}

    def reopen(self, page):
        # Preserve spelling, spacing, comments and rejected lines. Only a number
        # which still matches its original default can follow an intervening save.
        draft = page.draft
        if self.version == draft.version:
            return self
        reading = self.read(page.numeric, draft.values, page.ctx.lang, include_hidden=True)
        lines = self.text.splitlines(keepends=True)
        for key, value in reading.entries.items():
            if value == self.defaults.get(key) and value != draft.values[key]:
                index = reading.numbers[key] - 1
                new = re.sub(r"\d+(?=\s*\Z)", str(draft.values[key]), lines[index])
                if sum(map(len, lines)) + len(new) - len(lines[index]) > limits.TEXT_INPUT:
                    # The longer replacement cannot fit. Omit only this unchanged
                    # default, leaving the saved value and all user edits intact.
                    new = "\n"
                lines[index] = new
        # Even a rejected line can be corrected back to its old default.
        defaults = {k: draft.values[k] for k in self.defaults if k in draft.values}
        return NumberInput("".join(lines), draft.version, defaults)


def _skipped(switches, reading, lang):
    if reading.skipped:
        names = ", ".join(s.label(lang) for s in switches.values() if s.key in reading.skipped)
        return render("cr_skip_numbers", lang, fields=names)


class Numbers(announcer.Modal):
    def __init__(self, page):
        lang = page.ctx.lang
        super().__init__(title=render("cr_numbers", lang))
        self.page = page
        self.initial = page.retry.reopen(page) if page.retry else NumberInput(
            _number_text(page.numbers, page.draft.values, lang), page.draft.version,
            {s.key: page.draft.values[s.key] for s in page.numbers})
        self.raw = self.add_text(render("cr_line", lang), self.initial.text,
                                 style=discord.TextStyle.paragraph, max_length=limits.TEXT_INPUT)
        screen_tags.tag_form(self, page, marker="f")

    async def on_submit(self, it):
        page = self.page
        lang = page.ctx.lang
        switches = page.numeric
        submitted = NumberInput(self.raw.value, self.initial.version, self.initial.defaults)
        reading = submitted.read(switches, page.draft.values, lang)
        errors = []
        for n, _, code in reading.unread[:2]:
            if code == "not_available":
                switch = switches[reading.details[n]["key"]]
                reason = render("cr_allowed", lang, switch=switch.label(lang), values=_allowed(switch))
            else:
                reason = render("box_" + code, lang, **reading.details[n])
            errors.append(render("cr_problem", lang, n=n, reason=reason))
        if len(reading.unread) == 3:
            errors.append(render("cr_one_more", lang))
        elif len(reading.unread) > 3:
            errors.append(render("cr_more", lang, n=len(reading.unread) - 2))
        await page.act(it, "submit", submitted.edits(reading), submitted=submitted, errors=errors,
                       skipped=_skipped(switches, reading, lang))


def _allowed(s):
    if len(s.values) > 3 and s.values[1:] == tuple(range(s.values[1], s.high + 1)):
        return f"{s.values[0]}, {s.values[1]}–{s.high}"
    return ", ".join(map(str, s.values)) if s.values else f"{s.low}–{s.high}"


class Page(announcer.View):
    def __init__(self, ctx, cid, draft, spec, editable, asking):
        super().__init__(timeout=900)
        self.ctx, self.cid, self.draft = ctx, cid, draft
        self.edition = tick_menu.Edition()
        self.leave_notice = "cr_incomplete" if asking else "cr_discarded"
        self.retry = None
        self.numeric = {s.key: s for s in spec.switches if s.kind == "number"}
        self.numbers = []
        lang = ctx.lang
        if asking:
            self.asks = dict(asker="rules", kind="campaign_rules", invitation=False, reasons="consequences")
            kind = current().confirmation_kind(Action("campaign_rules"), Need(("consequences",), "", {}))
            yes, back = confirm.buttons(render("cr_confirm", lang), render("cr_back", lang), kind=kind)
            self.add(yes, "confirm")
            self.add(back, "return")
        else:
            self.controls(spec, editable)
        screen_tags.tag(self, "jrules", cid, _address(ctx, draft.version))

    def add(self, button, action):
        button.callback = partial(self.act, action=action)
        self.add_item(button)

    def controls(self, spec, editable):
        lang = self.ctx.lang
        values = self.draft.values
        row, flags = 0, []
        for s in spec.switches:
            if not s.shown(values):
                continue
            if s.kind == "choice":
                self.choice(s, values[s.key], row, editable)
                row += 1
            elif s.kind == "flag":
                flags.append(s)
            elif s.kind == "number":
                self.numbers.append(s)
        for i in range(0, len(flags), limits.OPTIONS):
            group = flags[i:i + limits.OPTIONS]
            options = [(s.key, s.label(lang), "") for s in group]
            ticked = tuple(s.key for s in group if values[s.key] == s.values[1])
            tick_menu.menu(self, options, ticks.Many(len(group)), ticked, render("cr_ticks", lang),
                           partial(self.tick, group=group), row=row, disabled=not editable)
            row += 1
        if self.numbers:
            self.add(discord.ui.Button(label=render("cr_numbers", lang), row=row, disabled=not editable), "numbers")
        if flags or row or self.numbers:
            blocked = not editable or not self.draft.dirty or bool(self.draft.check.block)
            self.add(discord.ui.Button(label=render("cr_save", lang), row=row, disabled=blocked,
                                       style=discord.ButtonStyle.success), "save")
        self.add(discord.ui.Button(label=render("cr_back", lang), row=row), "back")

    def choice(self, switch, value, row, editable):
        lang = self.ctx.lang
        menu = discord.ui.Select(placeholder=switch.label(lang), row=row, disabled=not editable, options=[
            discord.SelectOption(label=switch.value(v, lang), value=str(v), default=v == value)
            for v in switch.values])

        async def pick(it):
            if len(menu.values) != 1 or menu.values[0] not in switch.values:
                return await replies.refuse(it, "gone", self.ctx.db_path)
            await self.act(it, "edit", {switch.key: menu.values[0]})

        menu.callback = pick
        self.add_item(menu)

    async def tick(self, it, keys, *, group):
        await self.act(it, "edit", {s.key: s.values[s.key in keys] for s in group})

    def discarded(self, spec, *, writable):
        lang = self.ctx.lang
        before, after = self.draft.before, self.draft.values
        flags = [s for s in spec.switches if s.kind == "flag"]
        saved = [s for s in flags if before[s.key] == s.values[1]]
        ticked = [s for s in flags if after[s.key] == s.values[1]]
        changes = list(tick_menu.change_lines(lang, saved, ticked, lambda group: ", ".join(s.label(lang) for s in group),
                                               added="cr_added"))
        changes.extend(spec.changes(before, after, lang, include_flags=False))
        if not changes:
            return ""
        notice = self.leave_notice if writable else "cr_incomplete"
        return "\n".join([*changes, render(notice, lang, button=render("cr_save", lang))])

    async def act(self, it, action, edits=None, **options):
        return await show(it, self.ctx, self.cid, self, action, edits, **options)

    def refresh(self, spec, tx, pending, saved, notes, submitted, viewer):
        def retry(values):
            reading = self.retry.read(self.numeric, values, self.ctx.lang)
            return self.retry.edits(reading), reading.skipped

        return pending.refresh(spec, tx, self.cid, saved, self.ctx.lang, notes, viewer=viewer,
                               retry=retry if self.retry and not submitted else None)


def _card(ctx, camp, draft, spec, primary, asking, notes):
    lang = ctx.lang
    editable = camp.status == "active" and str(primary) == str(ctx.owner_id)
    page = Page(ctx, camp.id, draft, spec, editable, asking)
    lines = [render("cr_title", lang, campaign=escape_typed(camp.name), version=draft.version), *notes]
    if camp.status != "active":
        lines.append(render("refuse_ended", lang, campaign=escape_typed(camp.name)))
    elif not editable and not spec.fixed:
        lines.append(render("cr_owner", lang, user=mention(primary)))
    if asking:
        lines.extend(spec.changes(draft.before, draft.values, lang))
    else:
        lines.append(spec.listing(draft.values, lang, before=draft.before))
        if draft.dirty:
            lines.append(page.edition.pending(lang, "cr_save"))
        if page.numbers:
            lines.append(" · ".join(f"{s.label(lang)} {_allowed(s)}" for s in page.numbers))
    if draft.check.block:
        lines.append(localize(draft.check.block, lang))
    if draft.check.named:
        lines.append(render(spec.warning, lang))
    lines.extend(localize(w, lang) for w in draft.check.warnings)
    return "\n".join(lines), page


async def show(it, ctx, cid, page=None, action="open", edits=None, *, submitted=None, errors=(), skipped=None,
               recovered=False, fresh=False):
    path, lang = ctx.db_path, ctx.lang
    raw = submitted.text if submitted else None
    opening_numbers = action == "numbers"
    about = audience.About(actor=ctx.owner_id, campaign=cid, channel=ctx.channel_id, private=True)
    if not await replies.admit(it, audience.ACTOR_IF_GM, about, path, channel=True):
        return
    if page and page.edition.claimed:
        if raw is not None:
            return await _return_numbers(it, lang, (raw,))
        return await page.edition.old(it, path)
    spec = model.rules()
    leave_notice = page.leave_notice if page else "cr_discarded"
    if action == "return":
        leave_notice = "cr_unconfirmed"
    elif leave_notice == "cr_unconfirmed" and action in ("edit", "submit"):
        leave_notice = "cr_discarded"
    elif action in ("save", "confirm"):
        leave_notice = "cr_incomplete"
    post, asking, notify = "", False, ()
    notes = [render("cr_restart", lang)] if recovered else []
    if skipped:
        notes.append(skipped)
    try:
        with get_conn(path) as tx:
            svc = roster(tx)
            camp, member = svc.require_role(cid, it.user.id, audience.gm_roles(), read=True)
            primary = pings.primary_gm(tx, cid)
            draft = model.saved(svc, cid, spec)
            writable = member.role == primary_role() and camp.status == "active" and not spec.fixed
            if page and writable:
                if errors:
                    # Neither opening a form nor refusing its input replaces the live screen.
                    page.retry = submitted
                    page.leave_notice = leave_notice
                    return await replies.private(it, "\n".join([render("cr_nothing_saved", lang), *errors, *notes,
                                                                render("cr_retry", lang)]))
                if opening_numbers and page.draft.version == draft.version:
                    return await it.response.send_modal(Numbers(page))
            if page:
                page.edition.claim()
            if page and writable and action != "back":
                pending = page.draft.edit(spec, edits or {}, lang, notes)
                if page.draft.version != draft.version:
                    draft = page.refresh(spec, tx, pending, draft, notes, submitted, it.user.id)
                    action = "refresh"
                else:
                    draft = pending.preview(spec, tx, cid)
                if action in ("save", "confirm") and draft.dirty and not draft.check.block:
                    if draft.check != page.draft.check:
                        notes.append(render("cr_recheck", lang))
                    elif draft.check.named and action != "confirm":
                        asking = True
                    else:
                        try:
                            version, profile = svc.set_rules(it.user.id, cid, expected=draft.version,
                                                             quote=draft, **draft.values)
                        except model.Changed:
                            now = model.saved(svc, cid, spec)
                            draft = page.refresh(spec, tx, draft, now, notes, submitted, it.user.id)
                            notes.append(render("cr_recheck", lang))
                        else:
                            page.edition.saved = True
                            notes.append(render("cr_saved", lang))
                            if page.retry:
                                notes.append(render("cr_numbers_discarded", lang))
                            lines = [render("cr_post", lang, user=mention(it.user.id), campaign=escape_typed(camp.name))]
                            lines.extend(spec.changes(draft.before, draft.values, lang))
                            if draft.check.public:
                                lines.append(localize(draft.check.public, lang))
                            notify = pings.recipients(None, waiting=draft.check.notify)
                            post = "\n".join(lines)
                            values = spec.values(profile)
                            draft = model.Draft(version, values, values)
        if page and (action == "back" or not writable):
            loss = page.discarded(spec, writable=writable)
            if action == "back":
                embed, view = screen().roster(ctx, cid)
                return await replies.in_place(it, loss, view, embed=embed)
            if loss:
                notes.append(loss)
        retry = None
        if page and writable and not submitted and not page.edition.saved:
            retry = page.retry
            if retry:
                reading = retry.read(page.numeric, draft.values, lang)
                if notice := _skipped(page.numeric, reading, lang):
                    notes.append(notice)
        text, view = _card(ctx, camp, draft, spec, primary, asking, notes)
        if page and draft.dirty:
            view.leave_notice = leave_notice
        view.retry = retry
        lost_input = action == "refresh" and any(draft.values[k] != v for k, v in (edits or {}).items())
        if fresh:
            return await replies.private(it, text, view)
        if opening_numbers and writable and view.numbers:
            # The modal must be the first response. Bind it to the merged draft and
            # update the host too, so closing without submitting leaves the notice visible.
            await it.response.send_modal(Numbers(view))
            return await replies.edit_private(it, text, view, embed=None, fallback=True)
        sent = await replies.in_place(it, text, view, embed=None)
        if raw is not None and (not writable or lost_input):
            await _return_numbers(it, lang, (raw,), errors=errors)
        return sent
    except CharacterError as error:
        return await replies.reply_error(it, error, path)
    finally:
        if post:
            await announce(it, path, cid, post, lang, notify=notify)
