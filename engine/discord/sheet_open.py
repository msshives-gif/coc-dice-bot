"""Opening a sheet's page: from a command (private, or posted in the channel), by its tabs, and after a restart (the
shared sheet's own IDs, and a game's older pages read as tabs). What a page shows and its controls are
engine/discord/sheets.py's; who may see it is read again at every press (engine/table/audience.py::sheet_access).
"""
from __future__ import annotations

from functools import partial

import discord

from engine import launch
from engine.storage import builds
from engine.discord import form_drafts, replies, screen_tags, sheet_fields, sheet_list, sheets, sheet_navigation, sheet_viewer
from engine.discord.confirm import asks
from engine.discord.controls import on_message, stamped
from engine.discord.interactions import perform, present
from engine.discord.post_views import hold
from engine.storage.connection import get_conn
from engine.storage.generation import BARE_LIMIT
from engine.storage.one_tx import one_tx
from engine.table import audience, contracts, prompts, receipts
from engine.table.records import Action
from engine.text.i18n import render


def _where(it):
    """Where the pressed control is: "private" (a screen only its person sees), "public" (a post in the channel),
    or None when that cannot be told, which is never edited."""
    ephemeral = getattr(getattr(getattr(it, "message", None), "flags", None), "ephemeral", None)
    return "private" if ephemeral is True else "public" if ephemeral is False else None


def _public(it):
    """A press on a post in the channel, or on a message that cannot be told private."""
    return _where(it) != "private"


def _index_of(it, character, page, campaign=None, *, public=False):
    """The position of the page named ``page`` among the sheet's pages as its viewer sees them; the first if none."""
    if not page:
        return 0
    with get_conn(it.client.db_path) as tx:
        viewer = sheet_viewer._viewing(tx, it, character, campaign=campaign, public=public)
        pages = sheet_viewer._pages(tx, viewer) if viewer else ()
    return pages.index(page) if page in pages else 0


async def turn(it, character, *, index=0, page="", campaign=None, pressed=None, restored=False):
    """A tab: its page in place of the page it was pressed on. A private screen is turned for its person; a post in
    the channel only for its owner, and only by one of the post's own buttons, live or recovered.
    Anything else gets the page privately, and a page that cannot be drawn is said privately: the post
    is left as it was. The view pressed (``pressed``) stops once its page is replaced, so its time running out never
    takes the buttons of the page now shown; only a post actually turned is held for that. After a restart the
    game gates the page as for any restored screen."""
    held = pressed is not None and pressed.user == builds.owner(it.user.id)
    if not restored and not await sheet_viewer._may_see(it, character, campaign, held=held):
        return None

    def draw(public=False):
        position = _index_of(it, character, page, campaign, public=public) if page else index
        return sheets.draw(it, character, "page", position, restore=restored or None, campaign=campaign, public=public)

    if builds.current.get():
        return await replies.screen(it, *draw())
    where = _where(it)
    # A tab is navigation. The reader and sheet were checked above or at restore.
    # Only the exact stamped control on the owner's public sheet can turn that post.
    public_tab = where == "public" and campaign is None and on_message(it)
    if restored and not public_tab:
        from engine.discord import recovery
        if not recovery.only_you(it):
            return await replies.private(it, *draw())
    if where == "private" or public_tab:
        text, view = draw(public=where == "public")
        if view is None:
            return await replies.private(it, text)
        sent = await replies.edit_private(it, text, view)
        if sent is not None:
            if pressed is not None:
                pressed.stop()
            if where == "public":
                hold(view, getattr(it, "message", None))    # its buttons go when their time is up
            return sent
        # Discord refused the edit: the pressed view keeps its post, and the page goes privately.
    text, view = draw()
    return await replies.private(it, text, view)


async def reopen(it, character, page, *, campaign=None):
    """A game's own older page control, pressed after a restart, read as a tab of the shared page (the game's old-ID
    reader names the page). ``campaign``: the one a GM's old page was opened for, which was only ever private."""
    if campaign is not None and _where(it) != "private":
        return await replies.private(it, render("action_gone", replies.language(it.client.db_path, it)))
    if not await sheet_viewer._may_see(it, character, campaign):
        return None
    return await turn(it, character, page=page, campaign=campaign, restored=True)


async def open_page(it, character, *, page="", public=False, campaign=None):
    """A command's page as a new message: private, or posted in the channel (its owner's only), whose controls answer
    only the person who asked. ``page`` names it by key (the first page otherwise); ``campaign``: the campaign a GM
    asked for, kept by the page and its tabs. A page that cannot be drawn is said privately, never posted."""
    if not await sheet_viewer._may_see(it, character, campaign):
        return None
    index = _index_of(it, character, page, campaign, public=public)
    text, view = sheets.draw(it, character, "page", index, public=public, campaign=campaign)
    if view is None or not public:
        return await replies.private(it, text, view)
    first = it.followup.send if it.response.is_done() else it.response.send_message
    return await replies.send_parts(first, it.followup.send, text, view, embed=view.card)


async def restore(it, custom):
    """A stale navigation control reopens its screen. It cannot repeat a write."""
    lang = replies.language(it.client.db_path, it)
    match = sheets._TAG.fullmatch(custom) if len(custom) <= BARE_LIMIT else None
    if not match:
        return await replies.private(it, render("action_gone", lang))
    entrance = match[1] == "open"
    if match[11] and match[1] != "rows":
        return await replies.private(it, render("action_gone", lang))
    screen = "rows" if entrance or match[1] == "sec" else match[1]
    if screen == "list":
        from engine.discord import transfer
        if transfer.disabled_list_press(it, custom):
            return await transfer.disabled(it)
    # Old section IDs have no revision. A positional row from one is never safe to select.
    opened = None if entrance else int(match[10]) if match[10] else -1
    channel, character, user, index = map(int, match.groups()[1:5])
    window, row = (int(match[6]), int(match[7])) if match[6] else (0, 0)
    campaign = int(match[8] or match[9]) if match[8] or match[9] else None    # a GM's page or tab: the campaign it was opened for
    if screen == "list" and not character and match[6] and campaign is None and not match[10]:
        return await sheet_list.restore(it, channel, user, index, window, row)
    modal = it.type is discord.InteractionType.modal_submit
    kind = None if modal else it.data.get("component_type")
    if (screen == "list" and it.type is discord.InteractionType.component
            and transfer.list_picker(it) and launch.current().housekeeping
            and not any((character, index, match[6], campaign, match[10])) and max(channel, user) < 2**64):
        # Give's member picker saved the list owner, but not the sheet. Reopen
        # the cards so the owner can choose both again without making an offer.
        if not await sheet_viewer.allowed(it, user, channel):
            return
        text, view = sheets.draw(it, key="list", listing={"page": 0, "give": True}, restore=True)
        return await sheet_list.reopen(it, text, view)
    values = it.data.get("values") if kind == 3 else None
    picked = (isinstance(values, list) and len(values) == 1 and isinstance(values[0], str)
              and values[0].isdecimal() and values[0].isascii() and len(values[0]) <= 19)
    if screen == "edit" and kind == 3:  # a menu, never repeat a selection from an old page
        kind = 2
    if (match[10] and match[1] not in ("sec", "rows") or entrance and (modal or kind != 2 or window or row)
            or not modal and (it.type is not discord.InteractionType.component
                       or kind not in ((2, 3) if screen == "rows" else (2,)) or (kind == 3 and not picked))
            or max(channel, user) >= 2**64 or character >= 2**63 or (screen == "list") != (character == 0)
            or (screen == "rows") != bool(match[6]) or (screen == "rows" and index >= 10**4)
            or (campaign or 0) >= 2**63
            or (modal and screen not in ("form", "rows")) or (not modal and screen == "form")
            or max(window, row, int(values[0]) if picked else 0) >= 2**63):
        return await replies.private(it, render("action_gone", lang))
    hint = True
    if screen == "rows":
        editor = not campaign and screen_tags.marked(custom, sheet_navigation.EDITOR_ORIGIN)
        origin = ""
        if not editor and not campaign and screen_tags.marked(custom, ""):
            origin = custom.rsplit(":", 1)[1][:4]
        hint = (index, window, int(values[0]) if picked else row, editor, origin, bool(match[11]))
    if await sheet_viewer.allowed(it, user, channel, public=_where(it) == "public"):   # unknown: worded as private
        # A GM can navigate a section, but cannot submit its form or reopen an editor.
        # Reject these before looking for a saved answer to any submission.
        if campaign is not None and (modal or screen not in ("tab", "page", "rows")):
            if await sheet_viewer._may_see(it, character, campaign):
                await replies.refuse(it, audience.NOT_YOURS, it.client.db_path, audience=audience.OWNER)
            return
        if modal:
            if screen == "rows":
                with get_conn(it.client.db_path) as tx:
                    viewer = sheet_viewer._viewing(tx, it, character, lang, campaign=campaign)
                    place = sheet_viewer._find(tx, viewer, *hint) if viewer else None
                if place and place.defer_private:
                    await replies.defer_private(it)
            with get_conn(it.client.db_path) as conn, one_tx(conn, dry=True) as tx:
                saved = receipts.editor_saved(tx, it.id, custom if screen == "form" or screen_tags.marked(custom, "f") else None)
            if saved:
                again = (partial(sheets._redraw_rows, character=character, restore=hint, opened=opened) if screen == "rows"
                         else partial(sheets.redraw, character=character, editor_index=index))
                if form_drafts.returned(it):
                    return await form_drafts.expired(it, *again(it, saved), saved_before=True)
                return await present(it, saved, character, redraw=again)
        answer = form_drafts.unavailable if modal else None
        if modal and launch.current().sheet_editor:
            async def answer(it, reason):
                # Admission and duplicate-receipt checks ran above. Never fetch a draft or redraw here.
                return await form_drafts.give_back(it, form_drafts.incoming(it), header=reason, lang=lang,
                                                   recovery=True, reopen=False)
        if character and not await sheet_viewer._may_see(it, character, campaign, answer=answer):
            return None
        if screen == "tab":     # it names its page: opened as the live tab opens it
            return await turn(it, character, index=index, campaign=campaign, restored=True)
        text, view = sheets.draw(it, character or None, screen, index, restore=hint, campaign=campaign, opened=opened)
        shortcut = (view.retry_form(custom) if view and screen in ("form", "edit")
                    and launch.current().sheet_editor else "")
        if modal and screen_tags.marked(custom, "f") and not launch.current().sheet_editor:
            return await form_drafts.expired(it, text, view)
        if modal and launch.current().sheet_editor:
            key = form_drafts.retry_key(it)
            direction = ""
            if view:
                buttons = getattr(view, "form_buttons", {})
                if screen == "form":
                    key = shortcut or key
                    menu = getattr(view, "edit_select", None)
                    if not key:
                        # A fieldless submission can still carry a navigation hint.
                        choices = set(buttons) | {o.value for o in getattr(menu, "options", ())}
                        matches = [k for k in choices if screen_tags.marked(custom, sheet_fields.box_marker(k))]
                        if len(matches) == 1:
                            key = matches[0]
                    if not shortcut and menu and (option := next((o for o in menu.options if o.value == key), None)):
                        direction = form_drafts.direction(lang, menu, option.label)
                item = buttons.get(key)
                if not direction and item in view.children:
                    direction = form_drafts.direction(lang, item)
                    if not direction and screen == "rows":
                        menu = next((c for c in view.children if getattr(c, "options", None)
                                     and c.placeholder and not c.disabled), None)
                        if menu:
                            direction = render("form_row", lang, menu=menu.placeholder, button=item.label)
            return await form_drafts.give_back(it, form_drafts.incoming(it), header=direction,
                                               screen=text, view=view, recovery=True, lang=lang, reopen=False)
        if screen == "edit" and view and not launch.current().sheet_editor:
            # Old IDs identify only a page. The posted caption, when present, identifies its button.
            posted = getattr(getattr(it, "message", None), "components", ())
            caption = next((getattr(item, "label", "") for r in posted for item in getattr(r, "children", ())
                            if getattr(item, "custom_id", None) == stamped(custom)), "")
            for form in contracts.sheet_forms():
                if not form.box:
                    continue
                marked = screen_tags.marked(custom, sheet_fields.box_marker(form.key))
                if marked or caption in dict(form.replaces).values():
                    return await sheets.edit(it, character, form.key, index=index, fresh=True)
        if screen in ("edit", "rows") and screen_tags.marked(custom, "f") and not launch.current().sheet_editor:
            return await form_drafts.reopen_form(it, text, view, lang)
        if screen == "page" and campaign and view and launch.current().texts.exceptions and screen_tags.marked(custom, "ac"):
            text = render(launch.current().texts.exceptions.retry, lang) + "\n" + text
        elif modal and view is not None:
            text = render("sheets_unsaved", lang) + "\n" + (text or render("form_here", lang))
        elif view and screen == "rows" and not picked and not entrance and not view.selection_changed:
            retry = render("old_retry", lang)
            text = retry + "\n" + text
        elif screen == "edit" and view and not text:
            text = "\n".join(filter(None, (render("old_retry", lang), text)))
        if route := launch.current().sheet_recovery_hint(screen, index):
            text = "\n".join(filter(None, (text, render(route, lang))))
        return await replies.private(it, text, view)


# --- a sheet question after a restart: its Confirm asked again, and the screen its Cancel goes back to ---

def _asked_change(terms):
    saved = terms["change"]
    return contracts.Change(saved["kind"], saved["character"], tuple(contracts.Edit(**edit) for edit in saved["fields"]),
                            saved["reason"], saved["data"])


async def _again(it, button, asked):
    """A sheet question's Confirm after a restart (no live view), asked again from its stored terms as the live button would. A
    button with no stored question comes here only when an answer was saved for it (engine/discord/recovery.py), so
    the runner replays that answer before it would need any input: nothing is written."""
    if asked is None:
        def lost(call):
            raise RuntimeError("Missing input cannot authorize a write")

        return await perform(it, Action(button.kind, button.target), lost, confirm=button,
                             redraw=partial(sheets.redraw, character=button.target, removed=button.kind == "delete"))
    try:
        terms = asked.terms
        do, character = terms["do"], terms["character"]
        if do == "archive":
            from engine.discord import transfer
            return await transfer.toggle(it, character=character, key=do, revision=terms["revision"],
                                         confirm=button, asked=asked)
        if do in ("finish", "delete"):
            page = terms["page"]
        elif do == "change":
            change_ = _asked_change(terms)
            revision, command = terms["revision"], terms["command"]
            screen = sheet_viewer.Place(**terms["screen"]) if terms["screen"] else None
        elif do == "start":
            name, variant, limit, data = terms["name"], terms["variant"], terms["limit"], terms.get("data")
        elif do == "copy":
            name, limit = terms["name"], terms["limit"]
        else:
            raise KeyError(do)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise prompts.Unreadable(button.kind) from exc
    if do == "finish":
        return await sheets.finish(it, character, confirm=button, index=page, asked=asked)
    if do == "delete":
        return await sheets.delete(it, character, confirm=button, index=page, asked=asked, listing=terms.get("listing"))
    if do == "start":
        return await sheets.start(it, name, variant, limit=limit, data=data, confirm=button, asked=asked)
    if do == "copy":
        return await sheets.copy(it, character, name, limit=limit, confirm=button, asked=asked)
    return await sheets.change(it, change_, revision=revision, token=terms.get("token", ""), confirm=button,
                               screen=screen, command=command, asked=asked, campaign=terms.get("campaign"))


def _back(it, terms):
    """The page or section a question replaced, as it is now."""
    change = terms.get("change", {})
    if terms.get("origin_step"):
        from engine.discord import step_ticks, steps
        at = steps.Place(terms["character"], **terms["origin_step"])
        return steps._screen(it, at, ticks=step_ticks.resume(change.get("data", {}), at.revision))
    if change.get("kind") == "step":
        from engine.discord import steps
        return steps._screen(it, steps.Place(terms["character"], terms["revision"], change["data"]["step"]))
    if terms.get("listing"):
        return sheets.draw(it, key="list", listing=terms["listing"])
    if terms.get("screen"):
        return sheets.draw(it, terms["character"], "rows", place=sheet_viewer.Place(**terms["screen"]),
                            opened=terms.get("revision"))
    if terms.get("editor_page") is not None:
        return sheets.draw(it, terms["character"], "edit", terms["editor_page"])
    return sheets.draw(it, terms["character"], "page", terms.get("page") or 0)


asks("sheet", "sheet_view", _again, _back, shared=True)
asks("section_remove", "sheet_view", _again, _back, shared=True)
