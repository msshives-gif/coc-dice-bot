"""One bound preview on a guided frame or a host's own card. The host owns the terms and writer."""
from contextlib import contextmanager
from functools import partial

import discord

from engine.discord import delivery, replies, sheets
from engine.text.i18n import localize, render


def strip(view, preview, lang, *, save, edit=None, cancel=None, back="", leave=None, turn=None,
          discard=None, leaving=False, stale=False, embedded=False, icons=False):
    """Return the reason and leave question. Embedded cards can show the reason in their own terms."""
    if not preview.pending or leaving and not preview.dirty:
        raise ValueError("A preview needs its origin and only a dirty preview can ask about leaving")

    def add(role, title, callback, disabled=False):
        if not callback or not title:
            raise ValueError(f"Missing preview action: {role}")
        options = {}
        if not embedded and role in ("save", "discard"):
            options["style"] = discord.ButtonStyle.success if role == "save" else discord.ButtonStyle.danger
        if embedded:
            options["row"] = 0
            if role == "save":
                options.update(style=discord.ButtonStyle.primary if leaving else discord.ButtonStyle.success,
                               emoji="✅" if icons else None)
            elif role == "edit":
                options.update(style=discord.ButtonStyle.primary, emoji="✏️" if icons else None)
        button = sheets.Controls.add(view, title, callback, disabled=disabled, **options)
        if embedded:
            setattr(view, role + "_button", button)

    reason = render("steps_stale", lang) if stale else preview.reason
    add("save", localize(preview.save.label, lang), save, bool(reason))
    if leaving:
        add("discard", render(preview.discard, lang), discard)
        add("keep", render(preview.keep, lang), partial(turn, leaving=False))
        return [reason, render(preview.prompt, lang)]
    if choice := preview.edit:
        add("edit", localize(choice.label, lang), edit, choice.disabled or stale)
    if choice := preview.cancel:
        add("cancel", localize(choice.label, lang), cancel)
    if preview.back:
        add("back", back, partial(turn, leaving=True) if preview.dirty else leave)
    return [reason]


class Claim:
    """Reserve before the first await. Only a committed answer or delivered exit retires a preview."""
    def __init__(self):
        self.closed = ""
        self.in_flight = ""

    @property
    def refusal(self):
        return self.closed or self.in_flight

    @contextmanager
    def claiming(self, code="action_busy"):
        self.in_flight = code
        try:
            yield
        finally:
            self.in_flight = ""

    def finish(self, *, cancelled=False):
        self.closed = "action_already_cancelled" if cancelled else "action_already"

    async def private(self, it, callback, args, kwargs, *, lang):
        """Guard an embedded live preview and the forms opened on it. Public cards have their own lock."""
        if issue := self.refusal:
            return await replies.private(it, render(issue, lang))
        with self.claiming():
            result = await callback(*args, **kwargs)
            if not self.closed and delivery.record(it).replaced:
                self.closed = "action_replaced"
            return result
