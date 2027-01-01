"""A single edition owns the unsaved groups on one step, including hidden rows."""
from dataclasses import dataclass, replace
from functools import partial, wraps

from engine import launch
from engine.discord import replies, sheets, step_layout, tick_menu
from engine.table import contracts, steps
from engine.text import limits
from engine.text.i18n import localize, render


class Selection(tick_menu.Edition):
    def __init__(self, tx, at, panel, lang, title, previous=None, key=None, change=None, *,
                 judge=steps.verdict, show_names=True, pending_removal=None):
        super().__init__()
        self.drafts = {}
        self.lines = []
        self.handled = set()
        self.changes = []
        self.entries = {}
        self.over = False
        missing = 0
        removing = False
        for name, group in panel.groups().items():
            # A categorized list lets the player correct excess ticks across menus before Take.
            many = replace(group.many, most=len(group.choices)) if group.categories and group.many.most else group.many
            picks = contracts.Picks(group.choices, many=many)
            old = previous.get(name) if previous else None
            notes = []
            draft, _ = tick_menu.read(picks, at.revision, old, change if name == key else None, lang, notes)
            self.drafts[name] = draft
            removing |= any(k not in draft.keys for k in group.many.ticked)
            self.lines.extend(notes)
            self.over |= bool(steps.excess(group, draft.keys))
            if group.many.exact:
                missing += max(0, group.many.most - len(draft.keys))
            label = localize(group.label, lang)
            prefix = "" if label == localize(title, lang) else label + " · "
            self.changes.extend(tick_menu.change_lines(lang, group.many.ticked, draft.keys,
                                                       partial(tick_menu.names, picks=picks), prefix))
        self.dirty = bool(self.changes)
        self.values = {name: list(draft.keys) for name, draft in self.drafts.items()}
        verdict = judge(tx, at.character, at.step, self.values)
        for name, group in panel.groups().items():
            keys = self.drafts[name].keys
            entries = tuple(e for e in group.choices if (name, e.key) not in verdict.omitted)
            self.entries[name] = entries
            picks = contracts.Picks(entries, many=group.many)
            count, *more = tick_menu.lines(picks, keys, entries, lang)
            self.lines.extend((f"**{localize(group.label, lang)}** · {count}", *more))
            if not group.categories and len(entries) > limits.OPTIONS:
                self.lines.append(", ".join((tick_menu.MARK if e.key in keys else "") + e.label for e in entries))
            elif keys and show_names:
                self.lines.append(tick_menu.names(keys, picks))
        if not self.over:
            if self.dirty and not verdict.blocked:
                count = verdict.remaining or missing
                hint = pending_removal if removing and pending_removal else "ticks_more"
                self.lines.append(render(hint, lang, count=count)
                                  if count else self.pending(lang))
            self.lines.extend(verdict.lines)
            if verdict.blocked:
                self.lines.append(verdict.blocked)
        self.disabled = not self.dirty or self.over or bool(verdict.blocked)
        self.loss = self.discarded(lang, localize(title, lang), self.changes)

    def menus(self, view, control, label, redraw):
        entries = self.entries[control.key]
        many = control.many
        if control.categories:
            if many.most:
                many = replace(many, most=len(control.choices))
            groups = [(title, tuple(e for e in entries if e.category == name)) for name, title in control.categories]
        else:
            groups = [(label, entries)]
        menus = []
        for title, group in groups:
            for i in range(0, len(group), limits.OPTIONS):
                chunk = group[i:i+limits.OPTIONS]
                if not many.most:
                    # Keep the page in place, but only offer removals at zero.
                    held = self.drafts[control.key].keys
                    chunk = tuple(e for e in chunk if e.key in held) or chunk
                caption = title
                if len(group) > limits.OPTIONS:
                    caption = " · ".join((limits.fit(title, 44), limits.fit(chunk[0].label, 48),
                                          limits.fit(chunk[-1].label, 48)))
                item = tick_menu.menu(view, [(e.key, e.label, e.line) for e in chunk], many,
                                      self.drafts[control.key].keys, caption,
                                      partial(redraw, previous=self, key=control.key), transition=True, judged=True)
                self.handled.add(item)
                menus.append(item)
        return menus

    def button(self, view, panel, lang, take, *, row=4):
        control = steps.Control("take", render("ticks_take", lang), disabled=self.disabled, kind="commit")
        button = sheets.Controls.add(view, control.label, partial(take, previous=self), disabled=control.disabled, row=row)
        self.handled.add(button)
        view.kinds[button] = step_layout.kind(panel, control, launch.current())
        return button

    def route(self, at, destination, hint):
        if destination.step == at.step and destination.detail == at.detail and not destination.editor:
            return (self.drafts,), hint
        return (), "\n".join(filter(None, (self.loss, hint)))

    def bind(self, visible):
        """Claim inside the host dispatcher so a shared card already owns its message lock."""
        for item in visible:
            if item.custom_id:
                item.callback = self.guarded(item.callback, item in self.handled)

    def guarded(self, callback, handled):
        @wraps(callback)
        async def press(it):
            async with replies.host_lock(it):
                if not self.claim():
                    return await replies.private(it, render("ticks_late", replies.presser_language(it.client.db_path, it)))
                result = await callback(it)
                # Other exits such as Delete replace the frame with a separate prompt.
                if self.loss and not handled:
                    await replies.private(it, self.loss)
                return result
        return press


def resume(data, revision):
    """A cancelled Take already has the proposed keys in the existing confirmation."""
    if data.get("control") == "take" and isinstance(data.get("ticks"), dict):
        return ({k: tick_menu.Draft(revision, tuple(v)) for k, v in data["ticks"].items()},)
    return ()


@dataclass(frozen=True)
class Followups:
    """A proposed replacement. Each answer consumes one prompt. Only the final set is written."""
    keys: tuple[str, ...]
    waiting: tuple[str, ...]
    answers: tuple[tuple[str, str], ...] = ()
    skipped: tuple[str, ...] = ()

    def answer(self, value):
        key, *tail = self.waiting
        if value is None:
            return Followups(tuple(k for k in self.keys if k != key), tuple(tail), self.answers,
                             (*self.skipped, key))
        return Followups(self.keys, tuple(tail), (*self.answers, (key, value)), self.skipped)
