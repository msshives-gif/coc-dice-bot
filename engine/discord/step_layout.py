"""Compose one step with its host, keeping navigation in place across overflow pages."""
from __future__ import annotations

from functools import partial

import discord

from engine.discord import replies, sheets, step_place
from engine.discord.step_place import Place
from engine.table import steps
from engine.text import limits
from engine.text.i18n import LANGS, both, localize, render


class StepControls(sheets.Controls):
    async def check_build(self, it):
        return await step_place._admit(it, self.place, self.channel)

    interaction_check = check_build


def heading(name, title, number, count, lang, *, name_once=False):
    if name_once and lang == "both":
        first, second = (heading(name, title, number, count, loc) for loc in LANGS[:2])
        return both(first, second.removeprefix(f"{name} · "))
    return render("steps_head", lang, name=name, number=number, count=count, title=title)


def neighbours(order, current):
    i = order.index(current)
    return order[i-1] if i else "", order[i+1] if i+1 < len(order) else ""


def kind(panel, control, game):
    if control.key in game.step_discards:
        return "plain" if control.confirm else "discard"
    if control.kind == "discard":
        return "discard"
    if (control is panel.finish or control.key in game.step_commits
            or panel.preview and control is panel.preview.save):
        return "commit"
    if control.to or control.detail is not None:
        return "plain"
    return control.kind


def colours(visible, kinds, unfinished, *, fallback=False):
    """Highlight the outstanding action, or the next step once the work is done."""
    forward = []
    onward = []
    committing = False
    for item in visible:
        if not isinstance(item, discord.ui.Button):
            continue
        role = kinds.get(item)
        if role == "commit":
            item.style = discord.ButtonStyle.success
            if unfinished and not item.disabled:
                committing = True
        elif role == "discard":
            item.style = discord.ButtonStyle.danger
        elif item.style == discord.ButtonStyle.primary:
            item.style = discord.ButtonStyle.secondary
        if role == ("step" if unfinished else "next") and not item.disabled:
            forward.append(item)
        if role == "next" and not item.disabled:
            onward.append(item)
    if fallback and unfinished and not forward:
        forward = onward
    if not committing and len(forward) == 1:
        forward[0].style = discord.ButtonStyle.primary


def last_page(at, panel, display):
    if at.step == "review":
        count = len(panel.findings) if panel and panel.findings is not None else len(display)
        maximum = findings_window(count, 65535)[0]
    else:
        maximum = 65535 if panel and any(not c.many and len(c.choices) > limits.OPTIONS for c in panel.actions()) else 0
    return maximum


def step_menu(view, display, panel, navigate, lang, page=0):
    """A restricted panel keeps its allow-list. The default also routes ahead to unfinished work."""
    at = view.place
    allowed = panel.jumps if panel else ()
    first = next((s for s in display if s.available and s.missing), None)
    links = []
    for step in display:
        if allowed and (step.key not in allowed or not step.available):
            continue
        target = step if step.available else first
        if target:
            hint = "" if step.available else render("steps_first", lang, title=localize(target.title, lang))
            callback = partial(navigate, destination=at.route(steps.Target(target.key)), hint=hint)
            links.append((step.key, localize(step.title, lang), callback, None))
    if not allowed:
        links.append(("review", render("steps_review", lang),
                      partial(navigate, destination=at.route(steps.Target("review"))), None))
    draw_step_menu(view, links, lang, page=page, turn=partial(navigate, destination=at))


def draw_step_menu(view, links, lang, *, row=3, current="", order=(), descriptions=None, exits=(),
                   placeholder="", page=0, turn=None):
    """Draw the host's destinations in order. Only a paged menu needs a turn callback."""
    links = [*links, *exits]
    if not links:
        return None
    if len(links) > limits.OPTIONS:
        if turn is None:
            raise ValueError("A paged step menu needs a turn callback")
        # The menu window is local to this view. A restart restores the step itself.
        size = limits.OPTIONS - 2
        page = min(page, (len(links) - 1) // size)
        start = page * size
        # Resolve decoration before replacing game keys that could collide with an arrow.
        icons = _icons(links, current, order)
        window = []
        hints = {}
        for i, (key, title, callback, _) in enumerate(links[start:start+size]):
            window.append((str(i), title, callback, icons.get(key)))
            if descriptions and key in descriptions:
                hints[str(i)] = descriptions[key]
        if page:
            window.insert(0, ("back", render("steps_previous_page", lang),
                              partial(turn, menu_page=page-1), None))
        if start + size < len(links):
            window.append(("more", render("steps_next_page", lang),
                           partial(turn, menu_page=page+1), None))
        links, descriptions, order = window, hints, ()
    menu, = jumps(view, current, links, row=row, order=order, descriptions=descriptions,
                  placeholder=placeholder or render("steps_jump", lang))
    return menu


def _icons(links, current, order):
    icons = {}
    if current in order:
        back, forward = neighbours(order, current)
        icons = {back: "◀️", forward: "▶️"}
    icons.update({k: icon for k, _, _, icon in links if icon})
    return icons


def jumps(view, current, links, *, order=(), row=4, placeholder="", primary="", descriptions=None):
    """Direct jumps double as Back and Next on a full screen. Host exits can share the row.

    Each link is (key, translated caption, callback, icon). An explicit icon takes priority.
    """
    links = list(links)
    icons = _icons(links, current, order)
    if placeholder:
        if len(links) > limits.OPTIONS:
            raise ValueError("Too many step jumps")
        actions = {key: callback for key, _, callback, _ in links}

        async def pick(it, key):
            if key not in actions:
                return await replies.refuse(it, "gone", it.client.db_path)
            await actions[key](it)

        entries = [(k, title, (descriptions or {}).get(k, "")) for k, title, _, _ in links]
        return [sheets.Controls.choose_keys(view, entries, None, placeholder, pick, row=row, icons=icons)]
    buttons = []
    for key, title, callback, _ in links:
        style = discord.ButtonStyle.primary if key in (primary, current) else discord.ButtonStyle.secondary
        button = discord.ui.Button(label=title, emoji=icons.get(key), row=row, style=style, disabled=key == current)
        button.callback = callback
        view.add_item(button)
        buttons.append(button)
    return buttons


def pending(view, title, lang, *, prompt="", hint="", terms=""):
    """Present an already admitted, still open question with its host's original terms and route back."""
    header = render("waiting_unknown", lang) + " · " + title
    return view, "\n".join(filter(None, (header, prompt, hint, terms)))


def page_lines(page, lang):
    yield localize(page.title, lang)
    for key, value in page.fields:
        yield f"{localize(key, lang)} · {localize(value, lang)}"
    yield from page.lines
    yield localize(page.footer, lang)


def _windows(items, room):
    """Pack in declaration order. Menus need a whole row, even beside a short button row."""
    windows = [{}]
    left = room.copy()
    for item in items:
        if item.row is not None:
            continue
        for space in (left, room.copy()):
            row = next((i for i, width in enumerate(space) if width >= item.width), None)
            if row is not None:
                if space is not left:
                    windows.append({})
                    left = space
                windows[-1][item] = row
                left[row] -= item.width
                break
        else:
            raise ValueError("Leave a free row for step controls")
    return windows


class StepItems:
    """Collect a step's controls until the visible window can be attached to the Discord view."""
    _pending = None

    @property
    def children(self):
        return list(self._pending) if self._pending is not None else super().children

    def add_item(self, item):
        if self._pending is None:
            return super().add_item(item)
        self._pending.append(item)
        return self

    def place_items(self, place, go, lang, *, first=(), turn_names=None, prepare=None, compact=False):
        """Prepend any detached controls. Page turns join the same list through add_item."""
        if self._pending is None:
            self._pending = self.children
            self.clear_items()
        self._pending[:0] = first
        visible, info, window = arrange(self._pending, place, go, lang, turn_names=turn_names, compact=compact)
        self._pending = None
        # The host must bind callbacks before add_item wraps them in the shared post dispatcher.
        if prepare:
            prepare(visible, window)
        for item in visible:
            self.add_item(item)
        return visible, info, window


def arrange(items, place, go, lang, *, turn_names=None, compact=False):
    """Fixed rows repeat. Flow other controls into the remaining space, reserving paging when needed."""
    room = [limits.ROW_WIDTH] * limits.ROWS
    for item in items:
        if item.row is not None:
            room[item.row] -= item.width
    if min(room) < 0:
        raise ValueError("Too many fixed controls in a step row")
    windows = _windows(items, room)
    if len(windows) > 1:
        reserve = 1 if compact and len(windows) == 2 else 2
        row = next((i for i in reversed(range(limits.ROWS)) if room[i] >= reserve), None)
        if row is None:
            raise ValueError("Leave room for the step page buttons")
        room[row] -= reserve
        windows = _windows(items, room)
        page = min(place.window, len(windows)-1)
        earlier, later = turn_names or ("‹ "+render("steps_earlier", lang), render("steps_more", lang)+" ›")
        if reserve == 2 or page:
            go(earlier, place._replace(window=max(0, page-1)), "earlier", not page, row)
        if reserve == 2 or page + 1 < len(windows):
            go(later, place._replace(window=page+1), "later", page+1 == len(windows), row)
    else:
        page = 0
    visible = []
    for item in items:
        if item.row is None:
            if item not in windows[page]:
                continue
            item.row = windows[page][item]
        visible.append(item)
    return visible, f"{page+1}/{len(windows)}" if len(windows) > 1 else "", page


FINDINGS_PAGE = 10  # entries a Review page holds, whatever else shares the screen


def findings_window(count, page, size=FINDINGS_PAGE):
    """One page of ordered findings: (page, first index, end index, pages). A page past the end is the last one."""
    pages = max(1, -(-count // size))
    page = min(max(page, 0), pages-1)
    return page, page*size, min(count, (page+1)*size), pages


def findings_turns(turn, page, pages, lang, *, row=None):
    """Previous and Next between Review pages, only when there are several: turn(caption, page, key, disabled, row).
    A host composing its own Review adds them with its own buttons, after the page's controls."""
    if pages > 1:
        turn(render("sheets_previous", lang), page-1, "previous", not page, row)
        turn(render("sheets_next", lang), page+1, "more", page+1 >= pages, row)


def review(tx, at, display, findings, go, action, lang):
    """Page the ordered entries themselves, independently of the host's overflow controls."""
    entries = display if findings is None else findings
    if findings is not None:
        if at.code is None:
            raise ValueError("Findings require stable step codes")
    page, start, stop, pages = findings_window(len(entries), at.page)

    def turn(caption, to, key, disabled, row):
        go(caption, at._replace(page=to, window=0), key, disabled, row=row)

    findings_turns(turn, page, pages, lang, row=2)
    if any(entry.missing for entry in entries[start:stop]):
        yield render("steps_missing", lang)
    for i, entry in enumerate(entries[start:stop], start):
        row = (i-start)//5
        title = localize(entry.title, lang)
        step = entry if findings is None else next((s for s in display if entry.target and s.key == entry.target.step), None)
        number = step.stage[0] if step and step.stage else i+1
        label = f"{number}. " + render("steps_fix", lang, title=title)
        line = f"{number}. **{title}**"
        if findings is None and entry.summary:
            line += " · " + localize(entry.summary, lang)
        yield line
        if findings is not None and entry.reason:
            yield localize(entry.reason, lang)
        yield from ("• " + localize(m, lang) for m in entry.missing)
        if findings is None:
            destination = Place(at.character, step=entry.key, fixing=True, review_page=page if entry.code else None)
            go(label, destination, "fix", not entry.available, row=row)
        elif entry.action:
            action(label, entry.key, entry.disabled, row)
        elif target := entry.target:
            issue = step_place.problem(tx, at.character, display, target)
            if issue and not entry.reason:
                yield message(issue, lang)
            go(label, at._replace(page=page).route(target), entry.key, entry.disabled or bool(issue), row=row)


def message(issue, lang):
    return localize(issue, lang) if hasattr(issue, "code") else render(issue, lang)


def validate(panel, at, commands, lang):
    """Check host combinations before any callback is issued."""
    if not panel:
        return
    if at.step == "review":
        if panel.preview:
            raise ValueError("Review Panel.preview is unsupported, use Panel.finish with Control.host")
        if any(c.detail is not None or len(c.choices) > limits.OPTIONS for c in panel.actions()):
            raise ValueError("Review Control.detail and paged choices need a separate step")
    keys = [c.key for c in panel.actions() if c.host] + [f.key for f in panel.findings or () if f.action]
    if len(keys) != len(set(keys)):
        raise ValueError("Host actions need distinct Control.key and Finding.key values")
    if (any(c.host for c in panel.actions()) or any(f.action for f in panel.findings or ())
            or panel.preview and panel.preview.exit) and not commands.step_action:
        raise ValueError("Commands.step_action is required for host actions")
    if (preview := panel.preview) and preview.pending:
        if preview.edit and not preview.edit.disabled and not commands.step_edit_preview:
            raise ValueError("Preview.edit requires Commands.step_edit_preview")
        for key in ("preview_lost", preview.prompt, preview.discard, preview.keep):
            try:
                if not all(render(key, column).strip() for column in LANGS):
                    raise ValueError("blank")
            except (KeyError, ValueError, IndexError) as exc:
                raise ValueError(f"Preview needs Texts.entries for {key}") from exc
