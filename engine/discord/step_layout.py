"""Compose one step with its host, keeping navigation in place across overflow pages."""
from __future__ import annotations

from engine.discord import step_place
from engine.discord.step_place import Place
from engine.table import steps
from engine.text import limits
from engine.text.i18n import LANGS, localize, render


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


def arrange(items, place, go, lang):
    """Fixed rows repeat. Flow other controls into the remaining space, reserving paging when needed."""
    room = [limits.ROW_WIDTH] * limits.ROWS
    for item in items:
        if item.row is not None:
            room[item.row] -= item.width
    if min(room) < 0:
        raise ValueError("Too many fixed controls in a step row")
    windows = _windows(items, room)
    if len(windows) > 1:
        row = next((i for i in reversed(range(limits.ROWS)) if room[i] >= 2), None)
        if row is None:
            raise ValueError("Leave room for the step page buttons")
        room[row] -= 2
        windows = _windows(items, room)
        page = min(place.window, len(windows)-1)
        go("‹ "+render("sheets_previous", lang), place._replace(window=max(0, page-1)), "earlier", not page, row)
        go(render("sheets_next", lang)+" ›", place._replace(window=page+1), "later", page+1 == len(windows), row)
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


def review(tx, at, display, findings, go, action, lang):
    """Page the ordered entries themselves, independently of the host's overflow controls."""
    entries = display if findings is None else findings
    if findings is not None:
        if at.code is None:
            raise ValueError("Findings require stable step codes")
    page = min(at.page, max(0, (len(entries)-1)//10))
    start = page*10
    if len(entries) > 10:
        go(render("sheets_previous", lang), at._replace(page=page-1, window=0), "previous", not page, row=2)
        go(render("sheets_next", lang), at._replace(page=page+1, window=0), "more", start+10 >= len(entries), row=2)
    for i, entry in enumerate(entries[start:start+10], start):
        row = (i-start)//5
        title = localize(entry.title, lang)
        if findings is None:
            yield f"{i+1}. **{title}** · {localize(entry.summary, lang)}"
            yield from (localize(m, lang) for m in entry.missing)
            destination = Place(at.character, step=entry.key, fixing=True, review_page=page if entry.code else None)
            go(render("steps_fix", lang, title=title), destination, "fix", not entry.available, row=row)
            continue
        yield f"{i+1}. **{title}**"
        if entry.reason:
            yield localize(entry.reason, lang)
        label = f"{i+1}. "+render("steps_fix", lang, title=title)
        if entry.action:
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
