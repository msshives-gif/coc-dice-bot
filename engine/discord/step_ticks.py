"""A single edition owns the unsaved groups on one step, including hidden rows."""
from functools import partial, wraps

from engine import launch
from engine.discord import replies, step_layout, tick_menu
from engine.table import contracts, steps
from engine.text import limits
from engine.text.i18n import localize, render


class Selection(tick_menu.Edition):
    def __init__(self, tx, at, panel, lang, title, previous=None, key=None, change=None):
        super().__init__()
        self.drafts = {}
        self.lines = []
        self.handled = set()
        self.changes = []
        self.entries = {}
        over = False
        for name, group in panel.groups().items():
            picks = contracts.Picks(group.choices, many=group.many)
            old = previous.get(name) if previous else None
            notes = []
            draft, _ = tick_menu.read(picks, at.revision, old, change if name == key else None, lang, notes)
            self.drafts[name] = draft
            self.lines.extend(notes)
            over |= len(draft.keys) > group.many.most
            label = localize(group.label, lang)
            for sign, left, right in (("+", draft.keys, group.many.ticked), ("−", group.many.ticked, draft.keys)):
                if changed := [k for k in left if k not in right]:
                    self.changes.append(f"{label} {sign} " + tick_menu.names(changed, picks))
        self.dirty = bool(self.changes)
        self.values = {name: list(draft.keys) for name, draft in self.drafts.items()}
        verdict = steps.verdict(tx, at.character, at.step, self.values)
        for name, group in panel.groups().items():
            keys = self.drafts[name].keys
            entries = tuple(e for e in group.choices if (name, e.key) not in verdict.omitted)
            self.entries[name] = entries
            picks = contracts.Picks(entries, many=group.many)
            count, *more = tick_menu.lines(picks, keys, entries, lang)
            self.lines.extend((f"**{localize(group.label, lang)}** · {count}", *more))
            if len(entries) > limits.OPTIONS:
                self.lines.append(", ".join((tick_menu.MARK if e.key in keys else "") + e.label for e in entries))
            elif keys:
                self.lines.append(tick_menu.names(keys, picks))
        if self.dirty:
            self.lines.append(render("ticks_pending", lang))
        self.lines.extend(verdict.lines)
        if verdict.blocked:
            self.lines.append(verdict.blocked)
        self.disabled = not self.dirty or over or bool(verdict.blocked)
        self.loss = render("ticks_left", lang, step=localize(title, lang),
                           changes=" · ".join(self.changes)) if self.dirty else ""

    def menus(self, view, control, label, redraw):
        entries = self.entries[control.key]
        for i in range(0, len(entries), limits.OPTIONS):
            chunk = entries[i:i+limits.OPTIONS]
            title = label
            if len(entries) > limits.OPTIONS:
                title = " · ".join((limits.fit(label, 44), limits.fit(chunk[0].label, 48),
                                    limits.fit(chunk[-1].label, 48)))
            item = tick_menu.menu(view, [(e.key, e.label, e.line) for e in chunk], control.many,
                                  self.drafts[control.key].keys, title,
                                  partial(redraw, previous=self, key=control.key), transition=True, judged=True)
            self.handled.add(item)

    def button(self, view, panel, lang, take):
        control = steps.Control("take", render("ticks_take", lang), disabled=self.disabled)
        view.add(control.label, partial(take, previous=self), disabled=control.disabled, row=4)
        self.handled.add(view.children[-1])
        view.kinds[view.children[-1]] = step_layout.kind(panel, control, launch.current())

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
