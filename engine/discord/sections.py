"""One shared sheet section, its selected row, forms, list and links to other owner screens."""
from functools import partial

from engine import launch
from engine.storage import builds
from engine.storage.connection import get_conn
from engine.discord import controls, replies, sheet_page, sheets, sheet_navigation, sheet_viewer
from engine.discord.registry import PerGame
from engine.game import PICKERS
from engine.table import audience, contracts
from engine.text import limits
from engine.text.i18n import localize, render


_LINKS = {}
_game_links = PerGame(dict)


def _links():
    return _game_links.get(_LINKS)


def link(key, open_screen):
    """Register an owner screen a section can open with its current selection."""
    links = _links()
    if not key or key in links and not controls.same_callback(links[key], open_screen):
        raise ValueError(f"Invalid or duplicate section link {key!r}")
    links[key] = open_screen


def _refresh_intro(message, *, path, viewer, place, revision, card, rows):
    """Keep the exact window and selection belonging to these controls."""
    with get_conn(path) as tx:
        page = sheet_page.checked(contracts.sheet_view(tx, viewer.character, place.page, viewer,
                                                      sheet_viewer._place(viewer)))[0]
    current = next((s for s in page.sections if s.key == place.section), None)
    if not current or current.revision != revision or not current.form_intro_room:
        return {}
    fresh = sheet_page.card(card, [line for line in (current.intro, *rows) if line])
    return {"embed": fresh} if fresh != message.embeds[0] else {}


async def compare(it, *, choice, character, place, submit, back, lang):
    """Keep alternatives grey. The selected change owns the final confirmation and revision check."""
    view = sheets.Controls(it)
    for kind, title in choice.options:
        change = contracts.Change(kind, character, (), "", {"section": place.section, "row": place.row})
        view.add(localize(title, lang), partial(submit, change=change))
    view.add(render("action_cancel", lang), back)
    sheet_navigation.tag(view, it, "sec", character, 0, place)
    await replies.screen(it, localize(choice.preview, lang), view)


def draw(tx, it, viewer, place, lang, opened=None):
    """One section of a page: its rows, a select, Add, and Edit, Remove and actions for the selection. Only the
    owner gets the forms, the picker and the changes, and only where the game uses their screens."""
    character = viewer.character
    game = launch.current()
    forms = viewer.access == audience.EDIT and sheet_viewer._uses("sheet_edit")
    writes = viewer.access == audience.EDIT and bool(game.make_change) and sheet_viewer._uses("confirm")
    # Read before the rows: a write in between makes the screen stale, never current.
    revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (character,)).fetchone()
    pages = sheet_viewer._pages(tx, viewer)
    page = sheet_viewer._view_page(tx, viewer, pages.index(place.page))[0] if place.page in pages else None
    section = next((s for s in page.sections if s.key == place.section), None) if page else None
    if section is None:
        return render("action_gone", lang), None
    if section.token:
        revision = section.revision
    changed = section.positional and opened is not None and revision != opened
    if changed:
        place = place._replace(row=0)
    rows = section.rows
    selected = next((row for row in rows if row.id == place.row), None)
    # Keep the card's layout hint through rows that offer only the standard view.
    alternate = section.layouts and selected and selected.compact
    if alternate and not place.compact:
        place = place._replace(compact=sheet_navigation.compact_layout(it, section.key))
    elif not section.layouts:
        place = place._replace(compact=False)
    if section.heading:
        card = contracts.Page(section.heading, (), (), section.footer if forms else "", (), tone=page.tone,
                              more=page.more)
        numbers = {row.id: i for i, row in enumerate(rows, 1)}
        numbered = {row.id: f"{numbers[row.id]}. {row.line or row.label}" for row in rows}
        # Charge a newline per row, credit the first one when there is no intro.
        intro = max(section.form_intro_room, len(section.intro))
        room = sheet_page.layout(card)[-1] - intro + int(not intro)
        windows = limits.pages(rows, limits.OPTIONS, measure=lambda row: 1 + len(numbered[row.id]), limit=room)
    else:
        windows = limits.pages(rows, limits.OPTIONS)
    count = len(windows)
    window = limits.page_of(windows, selected) if selected else min(place.window, count - 1)
    shown = windows[window]
    here = place._replace(window=window, row=selected.id if selected else 0, defer_private=section.defer_private)
    binding = revision if section.positional else None
    move = partial(sheets.show, character=character, key="rows", campaign=viewer.campaign, opener=builds.owner(it.user.id),
                   opened=binding)
    lines = ["" if viewer.access == audience.EDIT else render("sheets_read_only", lang)]
    if changed:
        lines.append(render("sheets_changed", lang))
    view = sheets.Controls(it)
    view.selection_changed = changed
    if changed:
        view.stale_change = localize(section.stale_change, lang)
    if section.heading:
        body = [section.intro, *(numbered[row.id] for row in shown)]
        if not shown:
            body.append(section.empty)
        view.card = sheet_page.card(card, [line for line in body if line])
        if forms and section.form_intro_room and section.token:
            view.form_fields = partial(_refresh_intro, path=it.client.db_path, viewer=viewer, place=here,
                                       revision=revision, card=card, rows=body[1:])
    elif (alternate and here.compact or
          section.step_return and not section.layouts and selected and selected.compact):
        lines = [page.title, lines[0], *selected.compact]
    else:
        lines.extend((page.title, f"**{section.title}**"))
        for row in shown:
            lines += (sheet_navigation._row_line(row, "▸ "), *row.detail) if row is selected else (sheet_navigation._row_line(row),)
        if not shown:
            lines.append(section.empty)
    lines.extend((f"{window+1}/{count}" if count > 1 else "", section.full, section.blocked))
    if shown and section.heading:
        # A repeated name can be on a different page. Use the card's numbering throughout such a menu.
        repeated = len({row.label for row in rows}) != len(rows)
        options = [(str(row.id), f"{numbers[row.id]}. {row.label}" if repeated else row.label, row.brief)
                   for row in shown]
        view.choose_keys(options, str(here.row),
                         localize(section.title, lang),
                         lambda interaction, value: move(interaction, place=here._replace(row=int(value))))
    elif shown:
        view.choose(shown, here.row, localize(section.title, lang),
                    lambda interaction, row: move(interaction, place=here._replace(row=row)))
    submit = partial(sheets.change, revision=revision, token=section.token, screen=here)
    if forms and section.form and section.add:
        button = view.add(localize(section.add, lang), partial(sheets.edit, character=character, form_key=section.form,
                                                               place=here._replace(row=0)), disabled=bool(section.full))
        view.form_buttons["add:" + section.form] = button
    if viewer.access == audience.EDIT and (section.pick or section.host) and any(map(sheet_viewer._uses, PICKERS)):
        from engine.discord import picker  # the picker is drawn on top of this module
        host = dict(section.hosts).get("editor" if here.editor else here.origin, section.host)
        spot = picker.Spot(host or here._replace(window=0, row=0))
        view.add(localize(section.pick_label, lang) or render("sheets_pick", lang),
                 partial(picker.show, character=character, spot=spot),
                 disabled=bool(section.full))
    for target, title in section.buttons:
        greyed = target in section.greyed   # shown, not pressable now; a press that still arrives reaches the game
        if target.startswith("form:"):
            if forms:
                button = view.add(localize(title, lang), partial(sheets.edit, character=character, form_key=target[5:],
                                                                 place=here._replace(row=0)), disabled=greyed)
                view.form_buttons["add:" + target[5:]] = button
        elif writes:
            act = contracts.Change(target, character, (), "", {"section": section.key})
            view.add(localize(title, lang), partial(submit, change=act),
                     disabled=greyed)
    if forms and section.form and (selected or section.heading):
        can_edit = selected and (section.editable is None or selected.id in section.editable)
        button = view.add(render("sheets_edit", lang), partial(sheets.edit, character=character, form_key=section.form,
                                                              row=here.row, place=here,
                                                              expected=revision if section.token else None),
                          disabled=not can_edit)
        view.form_buttons["edit:" + section.form] = button
    if selected and forms:
        for form_key, title in section.edits:
            button = view.add(localize(title, lang), partial(sheets.edit, character=character, form_key=form_key,
                                                             row=selected.id, place=here))
            view.form_buttons["edit:" + form_key] = button
    if writes and section.heading and not selected and section.remove:
        view.add(localize(section.remove, lang), partial(move, place=here), disabled=True)
    if selected and writes:
        for kind, title in (("remove", section.remove),) * bool(section.remove) + selected.actions:
            act = contracts.Change(kind, character, (), "", {"section": section.key, "row": selected.id})
            # The number may name something else by now, so the write holds only for what was shown.
            view.add(localize(title, lang), partial(submit, change=act),
                     disabled=kind in selected.greyed)
        if choice := selected.choice:
            view.add(localize(choice.label, lang), partial(compare, choice=choice, character=character,
                     place=here, submit=submit, back=partial(move, place=here), lang=lang))
    if section.blocked:
        for item in view.children:
            if hasattr(item, "label"):
                item.disabled = True
    if forms:
        for key, title, needs_row in section.links:
            available = selected or not needs_row
            if key == "back" and here.origin:
                key = here.origin
            if key == "back":
                callback = (partial(sheets.show, character=character, key="edit", index=here.editor) if here.editor
                            else partial(sheets.show, character=character, place=here))
                view.add(localize(title, lang), callback)
                continue
            callback = (partial(_links()[key], character=character, place=here, revision=revision, row=selected)
                        if available else partial(move, place=here))
            greyed = needs_row and selected is not None and key in selected.greyed
            button = view.add(localize(title, lang), callback, disabled=not available or greyed)
            view.form_buttons["link:" + key] = button
    if window:
        view.add(render("sheets_previous", lang), partial(move, place=here._replace(window=window-1, row=0)))
    if window + 1 < count:
        view.add(render("sheets_next", lang), partial(move, place=here._replace(window=window+1, row=0)))
    if not (forms and section.step_return):
        view.add(render("sheets_view", lang), partial(sheets.show, character=character, place=here,
                                                      campaign=viewer.campaign, opener=view.user))
    if alternate:
        async def switch_layout(interaction):
            compact = sheet_navigation.compact_layout(interaction, section.key, choose=not here.compact)
            await move(interaction, place=here._replace(compact=compact))

        view.add(localize(section.layouts[here.compact], lang), switch_layout)
    text = "\n".join(localize(line, lang) for line in lines if line)
    sheet_navigation.tag(view, it, "sec" if section.heading else "rows", character, 0, here,
                         viewer.campaign, opened=binding)
    if forms and section.step_return:
        key, label = section.step_return
        attach_return(tx, it, view, character, revision, key, localize(label, lang))
    return text, view


def attach_return(tx, it, view, character, revision, key, label):
    """A section and its nested menus share the same restartable exit."""
    from engine.discord import steps
    from engine.table.steps import ordered
    step = next((s for s in ordered(tx, character) if s.key == key), None)
    if not step:
        return False
    at = steps.Place(character, revision, key, code=step.code)
    steps.EditorLink(at, it.channel_id).attach(view, label)
    return True
