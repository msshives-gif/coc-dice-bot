"""The private sheet list. The owner can go straight to a sheet or choose one to see its actions.

A short list with no categories or detail uses a button per sheet. A menu and its card keep the
category, page and sheet number across a restart. No navigation control ever confirms a deletion.
"""
from __future__ import annotations

from functools import partial

import discord

from engine import launch
from engine.config import settings
from engine.discord import (
    picker, pick_layout, pick_listing, replies, screen_tags, sheets, sheet_navigation, sheet_viewer, steps,
)
from engine.table import audience, contracts
from engine.text.i18n import localize, render


def _entries(tx, viewer):
    owned = {str(number): (name, variant) for number, name, variant in tx.execute(
        "SELECT character_id, name, variant FROM characters WHERE owner=? ORDER BY character_id", (viewer.user,))}
    game = launch.current()
    if game.made_requires_gm or game.made_owner_access:
        owned = {k: pair for k, pair in owned.items()
                 if not contracts.made(pair[1]) or audience.sheet_access(tx, viewer.user, int(k))}
    if not game.sheet_entries:
        archived = {str(n) for n, in tx.execute(
            "SELECT character_id FROM archived_characters JOIN characters USING(character_id) WHERE owner=?",
            (viewer.user,))}
        revisions = dict(tx.execute("SELECT character_id,revision FROM characters WHERE owner=?", (viewer.user,)))
        lang = viewer.lang

        def entry(key, name, variant):
            # A record its maker answers for (a card) says so wherever records are listed.
            mark = f" · {render(game.variants[variant], viewer.lang)}" if contracts.made(variant) else ""
            # Archived answers can belong to an older format. Only live sheets can resume.
            if (not mark and key not in archived and game.creation_state
                    and contracts.creation_state(tx, int(key)).next is not None):
                mark = " · " + render("sheets_draft", lang)
            label = f"#{key} {name}{mark}"
            if not game.housekeeping or contracts.made(variant):
                return contracts.SheetEntry(key, label, category="live")
            retired = key in archived
            actions = [] if retired else [("view", render("archive_view", lang))]
            actions.append(("delete", render("sheets_delete", lang)))
            note = "archive_note" if settings.DISCORD_GIVE else "archive_note_no_give"
            card = contracts.Card(() if retired else (render(note, lang),),
                                  tuple(actions), danger=("delete",))
            if retired:
                label = f"{render('archive_old', lang)} · {label}"
            return contracts.SheetEntry(key, label, category="archived" if retired else "live", card=card,
                                        toggle="restore" if retired else "archive", revision=revisions[int(key)])

        categories = (("live", render("archive_live", lang)), ("archived", render("archive_old", lang)))
        return contracts.Picks(tuple(entry(key, *row) for key, row in owned.items()),
                               categories if archived.intersection(owned) else ())
    picks = pick_listing._checked(contracts.sheet_entries(tx, viewer))
    if any(not isinstance(entry, contracts.SheetEntry) or entry.key not in owned for entry in picks.entries):
        raise ValueError("A sheet list may only offer the viewer's own sheets")
    return picks


def allows_delete(tx, viewer, character):
    """Recheck an entry under the writer's lock for games using the default deletion question."""
    entry = next((e for e in _entries(tx, viewer).entries if e.key == str(character)), None)
    if entry is None:
        return False
    if entry.card is None:
        return True  # opens a sheet with its own Delete
    card = pick_listing._card(entry.card)
    return "delete" in dict(card.actions) and "delete" not in card.greyed


def _state(spot):
    return dict(category=spot.category, page=spot.page, entry=spot.entry)


async def _move(it, there):
    return await replies.screen(it, *sheets.draw(it, key="list", listing=_state(there)))


async def _manage(it):
    return await replies.screen(it, *sheets.draw(it, key="list", listing={"page": 0}))


def _offers_give(entry):
    game = launch.current()
    return (entry.card is not None and entry.toggle == "archive" and game.uses("sheet_edit")
            and game.housekeeping and settings.DISCORD_GIVE)


def _detail(it, view, spot, entry, lang):
    game = launch.current()
    number = int(entry.key)
    card = pick_listing._card(entry.card)

    def action(kind):
        if kind == "view":
            return partial(sheets.show, character=number)
        if kind == "edit":
            if game.uses("sheet_edit"):
                return partial(sheets.show, character=number, key="edit")
        if kind == "delete" and game.uses("confirm") and (game.delete_sheet or game.forget_sheet):
            return partial(sheets.delete, character=number, listing=_state(spot))
        raise ValueError(f"Unavailable sheet list action: {kind}")

    def offered(kind):
        callback = action(kind)
        if kind not in card.greyed:
            return callback
        if card.lines:
            return partial(replies.private, text="\n".join(localize(line, lang) for line in card.lines))
        return partial(replies.refuse, reason="gone", db_path=it.client.db_path)

    pick_listing.card_actions(view, card, lang, offered)
    view.add(render("browse_back", lang), partial(_move, there=spot._replace(entry="")))
    if entry.toggle and game.uses("sheet_edit"):
        from engine.discord import sheet_editor
        key = {"archive": "sheets_archive", "restore": "sheets_restore"}[entry.toggle]
        from engine.discord import transfer
        if game.archive_in_editor:
            write = partial(sheet_editor.write, token=entry.token, listing=_state(spot))
        else:
            write = transfer.toggle
        view.add(render(key, lang), partial(write, character=number, key=entry.toggle, revision=entry.revision),
                 disabled=entry.toggle_disabled)
        if _offers_give(entry):
            view.add(render("give_button", lang), partial(transfer.picker, character=number))
    return (pick_layout._listed(entry), *card.lines)


def draw(tx, it, viewer, index, listing):
    lang = viewer.lang
    picks = _entries(tx, viewer)
    title = picks.title or render("sheets_list", lang)
    hint = ""
    if listing and listing.get("give"):
        if any(_offers_give(e) for e in picks.entries):
            hint = f"{render('sheets_list', lang)} → **{render('give_button', lang)}**\n"
        else:
            hint = render("give_need_sheet", lang) + "\n"
    view = sheets.Controls(it)

    def inbox():
        if launch.current().housekeeping:
            from engine.discord import transfer
            transfer.inbox_button(tx, view, viewer)

    # Keep the short list's direct-open buttons. Manage opens the same entries as cards.
    direct = not launch.current().sheet_entries and not picks.categories and (not listing or listing == {'category': ''})
    menu = not direct and bool(picks.categories or any(e.card for e in picks.entries))
    starts = launch.current().sheet_starts if launch.current().uses("step_start") else None
    if not menu and not picks.entries:
        inbox()
        if starts:
            steps.starts(it, view, lang, starts)
        return hint + render("sheets_empty", lang), sheet_navigation.tag(view, it, "list", None, 0) if view.children else None
    state = listing or {}
    default = "live" if picks.categories and not launch.current().sheet_entries and not listing else ""
    spot = picker.Spot(category=state.get("category", default), page=state.get("page", index), entry=state.get("entry", ""))
    if "code" in state:
        category = pick_listing._found(state["code"], dict(picks.categories), 10**4)
        spot = spot._replace(category=category)
    entry = next((e for e in picks.entries if e.key == spot.entry), None)
    if entry and entry.card:
        lines = _detail(it, view, spot, entry, lang)
    else:
        if entry:
            return sheets.draw(it, int(entry.key))
        notes = (render("browse_gone", lang),) if spot.entry else ()

        def buttons(shown, count, page):
            for item in shown:
                view.add(pick_layout._marked(item), partial(sheets.show, character=int(item.key)))
            sheets._arrows(view, count, page, "list", None, lang)

        # Reserve two arrows and Manage. With all three offer controls and
        # both creation buttons, a direct list has room for 17 sheets.
        if not menu:
            inbox()
        room = 22 - len(view.children) - (2 if starts else 0)
        lines, spot = pick_listing.listing(
            view, picks, spot._replace(entry=""), lang, title=title, notes=notes, move=_move, search=None,
            page_size=10 if menu else min(room, sheets._BATCH),
            buttons=None if menu else buttons)
        if starts:
            steps.starts(it, view, lang, starts)
        if menu:
            inbox()
    if not menu:
        if any(e.toggle for e in picks.entries):
            view.add(render("give_manage", lang), _manage)
        return hint + title, sheet_navigation.tag(view, it, "list", None, spot.page)
    code = pick_listing.code(spot.category, 10**4)
    # Even the longest user/channel pair keeps the category. Drop the selection before the page.
    head = f"{it.user.id}.{code}"
    detail = next(d for d in (f"{head}.{spot.page}.{spot.entry or 0}", f"{head}.{spot.page}.0", f"{head}.0.0")
                  if screen_tags.fits("jlist", it.channel_id, 0, d))
    text = "\n".join(localize(line, lang) for line in lines if line)
    return hint + text, screen_tags.tag(view, "jlist", detail=detail, ctx=it)


async def reopen(it, text, view):
    """An old press that could only be recovered as navigation, never as an action."""
    if view:
        text = render("sheets_again", replies.language(it.client.db_path, it)) + "\n" + text
    return await replies.private(it, text, view)


async def restore(it, channel, user, code, page, number):
    """Follow a category or sheet selection. An ambiguous old button only reopens its screen."""
    if not await sheet_viewer.allowed(it, user, channel):
        return None
    lang = replies.language(it.client.db_path, it)
    kind = it.data.get("component_type")
    values = it.data.get("values")
    state = dict(code=code, page=page, entry=str(number) if number else "")
    if (it.type is not discord.InteractionType.component or kind not in (2, 3)
            or max(channel, user) >= 2**64 or max(page, number) >= 2**63 or code >= 10**4):
        return await replies.private(it, render("action_gone", lang))
    if kind == 3:
        value = values[0] if isinstance(values, list) and len(values) == 1 else None
        if not isinstance(value, str) or len(value) > pick_listing.KEY_LIMIT + 2:
            return await replies.private(it, render("action_gone", lang))
        if value.startswith("c:"):
            state = dict(category=value[2:])
        elif value.startswith("e:") and value[2:].isdecimal():
            state["entry"] = value[2:]
        else:
            return await replies.private(it, render("action_gone", lang))
    text, view = sheets.draw(it, key="list", listing=state, restore=True)
    if kind == 2:
        return await reopen(it, text, view)
    return await replies.private(it, text, view)
