"""Run a journal action and present the committed answer to its audience."""
from __future__ import annotations

from collections.abc import Callable
from functools import partial

import discord

from engine.table import shown_ids
from engine.storage import builds
from engine.config import GAME
from engine.launch import logger
from engine.game import resolve
from engine.discord import (
    sheet_receipts, campaign_screen, confirm as confirmation, controls, delivery, notifications, post_views, replies,
)
from engine.discord.forms import fit_report
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.table import actions, action_preview, contracts, prompts, receipts
from engine.table.confirmation import Button
from engine.table.records import Action, Call, Expect, Outcome, Request, Viewer
from engine.text import limits, refusals
from engine.text.i18n import Msg, localize, render

log = logger(__name__)

Writer = Callable[[Call], Outcome]
Redraw = Callable[[discord.Interaction, Outcome], tuple[str, discord.ui.View | None]]


def _lines(it, outcome, viewer, place, lang):
    with get_conn(it.client.db_path) as tx:
        lines = contracts.tell(tx, outcome, viewer, place)
    if isinstance(lines, str):
        lines = (lines,)
    if not isinstance(lines, (tuple, list)) or not all(isinstance(line, str) for line in lines):
        raise TypeError("tell must return text lines")
    text = "\n".join(localize(line, lang) for line in lines)
    if place != "refusal" and not text.strip():
        raise ValueError("tell returned no text")
    return text


def _destination(it):
    with get_conn(it.client.db_path) as tx:
        sheet_receipts.guard_link(tx, it.channel_id)


async def send_public(it, *args, from_private=False, channel_only=False, notify=(), **data):
    """Avoid a reply to a message that only the presser can see."""
    if notify:
        _destination(it)
        send = partial(send_public, it, from_private=from_private, channel_only=channel_only)
        return await replies.addressed(it, send, args, data, notify)
    flags = getattr(getattr(it, "message", None), "flags", None)
    if from_private or getattr(flags, "ephemeral", False):
        if not it.response.is_done():
            try:
                await it.response.defer()
            except discord.HTTPException:
                pass
        channel = getattr(it, "channel", None)
        if channel_only and not hasattr(channel, "send"):
            channel = it.client.get_channel(it.channel_id)
        if hasattr(channel, "send") and str(channel.id) == str(it.channel_id):
            _destination(it)
            try:
                with notifications.attempt(data):
                    sent = await channel.send(*args, **data)
                delivery.shown(it)
                return sent
            except (discord.HTTPException, OSError) as error:
                # Games with an uncertainty notice can avoid duplicating a possible success.
                if GAME.texts.uncertain_post and getattr(error, "status", None) not in (403, 404):
                    raise
                # A deferred private answer cannot stand in for a shared channel card.
                if channel_only or (not notifications.addressed(data)
                                    and not isinstance(error, (discord.HTTPException, PermissionError))):
                    raise
                notifications.fallback(data, error)
        elif channel_only:
            raise PermissionError("Channel unavailable")
    _destination(it)
    with notifications.attempt(data):
        if it.response.is_done():
            return await it.followup.send(*args, wait=True, **data)
        return await it.response.send_message(*args, **data)


def _channel_lines(it, outcome, viewer, lang):
    """What the game tells the table about this change: empty when it is the presser's alone."""
    with get_conn(it.client.db_path) as tx:
        lines = contracts.tell(tx, outcome, viewer, "channel")
    if isinstance(lines, str):
        lines = (lines,)
    if not isinstance(lines, (tuple, list)) or not all(isinstance(line, str) for line in lines):
        raise TypeError("tell must return text lines")
    return "\n".join(localize(line, lang) for line in lines if line.strip())


async def _publish(it, outcome, viewer, lang, *, confirmed, body=None, receipt_shown=False, channel_only=False):
    body = body or _lines(it, outcome, viewer, "channel", lang)
    before = delivery.record(it).sent
    send = partial(send_public, it, from_private=confirmed, channel_only=channel_only)
    if channel_only:
        send = sheet_receipts.campaign_sender(it, send, partial(_destination, it))
    try:
        view = resolve(GAME.commands.event_controls)(it, outcome) if GAME.commands.event_controls else None
        sent = await replies.send_parts(send, send, body, view, notify=outcome.notify, ping_it=it,
                                        allowed_mentions=discord.AllowedMentions.none())
        if sent is None:
            raise RuntimeError("No public response")
        return
    except (discord.HTTPException, OSError):
        if delivery.record(it).sent != before:
            raise  # don't send an entire second copy after an earlier part succeeded
    if outcome.tests:
        with get_conn(it.client.db_path) as tx:
            notice = replies.uncertain_post(lang, "action_private", id=shown_ids.shown(tx, outcome.tests[0]))
    else:
        notice = replies.uncertain_post(lang)
    private = (render("action_saved", lang) + " " + notice if receipt_shown
               else notice + "\n" + _lines(it, outcome, viewer, "private", lang))
    private = notifications.failure(it, lang, private)
    # Never track this as a public post.
    sent = await replies.private(it, private, allowed_mentions=discord.AllowedMentions.none(),
                                 log_failure=False)
    if sent is None:
        raise RuntimeError("Private delivery failed")
    return delivery.Status.SAVED


async def _answer(it, body, view=None, *, replace_prompt=False, log_failure=True, tries=1, **fields):
    """In place of the private prompt or screen pressed when asked (replies.in_place), else a new private message."""
    if replace_prompt:
        return await replies.in_place(it, body, view, log_failure=log_failure, tries=tries, **fields)
    return await replies.private(it, body, view, log_failure=log_failure,
                                 **{k: v for k, v in fields.items() if v is not None})


async def _dismiss(it, body):
    return await confirmation.deliver(it, body)


def _inline_quote(prompt, final_block=""):
    """Keep the game's mandatory closing lines next to Confirm, even with a file."""
    link = "\n📎 Review.txt"
    if not final_block:
        return limits.fit(prompt, limits.MESSAGE - 180, lines_only=True) + link
    last = "\n" + final_block
    room = limits.MESSAGE - 160 - len(link) - len(last)
    return limits.fit(prompt.removesuffix(last), room, lines_only=True) + link + last


async def ask_confirmation(it, result, lang, answer, *, ask=None, confirm=None, clock=None, reopened=False):
    """The question before a write, with its Confirm and Cancel (engine/discord/confirm.py). When the terms changed
    under a pressed Confirm, the new question replaces the old one; a question asked from a private screen its asker
    can put back replaces that screen. Otherwise it is a new private message. Its terms are stored first, so a press
    after a restart reads the same ones."""
    prompt = localize(result.need.text, lang)
    # A contextual notice on a private question is independent of the terms of the write.
    if isinstance(result.detail, Msg):
        prompt = localize(result.detail, lang) + "\n" + prompt
    fields = {"embed": None}
    if ask and ask.terms.get("attach_report"):
        prompt = fit_report(prompt, fields, limits.MESSAGE - 160)
    elif ask and ask.attach_overflow and len(prompt) > limits.MESSAGE - 160:
        # Only the inline preview is shortened. The fingerprint and file use the entire question.
        fields["quote"] = prompt
        prompt = _inline_quote(prompt, result.need.shown.get("final_block", ""))
    if reopened and result.why == "out_of_date":
        prompt = render("sheets_again", lang) + "\n" + prompt
    elif result.why:
        prompt = reason(result.why, lang) + "\n" + prompt
    view = confirmation.Decision(result.confirmation, lang, answer, ask=ask)
    if ask and ask.asker == "roll" and "start" in ask.terms and GAME.commands.roll_preview:
        resolve(GAME.commands.roll_preview)(it, view, ask.terms["start"], result.confirmation)
        for index, item in enumerate(view.children[2:]):
            item.custom_id = f"rv{index}:" + view.button.encode()[2:]
    prompts.remember(it.client.db_path, view.button, view.asked, clock=clock,
                     parts=result.confirmation)
    if builds.current.get():
        return await replies.edit_private(it, prompt, view, **fields)
    # The screen becomes the question: one more try if Discord refuses that first edit, then a new message (the
    # screen's own controls still refuse a stale press). A question has no card, so a card on the screen goes.
    first = bool(ask and ask.in_place and confirm is None and replies.on_private_screen(it))
    if confirm is not None:
        return await confirmation.deliver(it, prompt, view, **fields)
    here = first
    return await _answer(it, prompt, view, replace_prompt=here, tries=2 if first else 1, **fields)


def reason(why, lang, *, roll=False):
    """Only explicit catalogue messages and recognized reasons reach the player."""
    if isinstance(why, Msg):
        return localize(why, lang)
    return render(refusals.runner_key(why, roll=roll), lang)


def _owner(it, character):
    """Use the same subject for a step's request and its committed redraw."""
    subject = delivery.record(it).sheet
    if subject and character is not None:
        return subject.check(it, character).owner
    return str(builds.owner(it.user.id, character))


def _viewer(path, actor, character):
    if character is not None:
        with get_conn(path) as tx:
            if not tx.execute("SELECT 1 FROM characters WHERE owner=? AND character_id=?",
                              (actor, character)).fetchone():
                character = None
    return Viewer(actor, character)


def _saved(path, result, lang):
    if result.tests:
        with get_conn(path) as tx:
            return render("action_test_saved", lang, id=shown_ids.shown(tx, result.tests[0]))
    return render("action_saved", lang)


async def announcements(it, result, *, receipt=None):
    path = it.client.db_path
    for post in result.announcements:
        lang = replies.language(path, it)
        if post.targets is None:
            await post_views.announce(it, path, post.campaign, post.text, lang, notify=post.notify)
        else:
            await post_views.publish(it, path, post.campaign, post.targets, post.text, lang,
                                     receipt=receipt, notify=post.notify)


async def present(it, result, character, *, public=False, confirm=None, redraw=None, announce=False, unlinked=False, attach_report=False):
    """A committed request must never reach the pre-commit retry advice.

    With announce, the table sees what the game tells the channel about the change, whoever pressed what:
    the post goes out first, and the presser still gets the private answer with the screen.
    """
    if result.status not in ("done", "replayed"):
        delivery.record(it).status = delivery.Status.REFUSED
        await replies.private(it, reason(result.why, replies.presser_language(None, it)))
        return delivery.Status.REFUSED

    async def send():
        path = it.client.db_path
        lang = replies.language(path, it)
        viewer = _viewer(path, _owner(it, character), result.made.character or character)
        if public and result.status == "done":
            if confirm:
                await _dismiss(it, _saved(path, result, lang))
            return await _publish(it, result, viewer, lang, confirmed=bool(confirm))
        posted = False
        status = delivery.Status.DELIVERED
        channel = _channel_lines(it, result, viewer, lang) if announce and result.status == "done" else ""
        if channel and builds.current.get():
            with builds.outside_press():
                status = await _publish(it, result, viewer, lang, confirmed=True, body=channel, channel_only=True)
            channel = ""
        if channel and confirm and redraw:
            return await _confirmed(it, result, viewer, lang, redraw, channel)
        if channel:
            if confirm:
                await _dismiss(it, _saved(path, result, lang))
            status = await _publish(it, result, viewer, lang, confirmed=bool(confirm), body=channel,
                                    channel_only=bool(confirm and confirm.kind == "gm"))
            if redraw is None:
                return status  # a command: the post is its answer
            posted = True
        text = (render("box_previous", lang) if "form_retry" in result.redraw and "unchanged" not in result.redraw
                else _lines(it, result, viewer, "private", lang))
        if unlinked:
            text += "\n" + campaign_screen.text("change_unlinked", lang)
        if press := builds.current.get():
            if result.status == "replayed":
                return await replies.private(it, text)
            async with replies.host_lock(it):
                screen, view = redraw(it, result) if redraw and not press.closed else ("", None)
                await replies.edit_private(it, "\n".join(filter(None, (text, screen))), view,
                                           embed=getattr(view, "card", None))
            return status
        screen, view = redraw(it, result) if redraw else ("", None)
        body = "\n".join(filter(None, (text, screen)))
        fields = {}
        if attach_report:
            body = fit_report(body, fields)
        # Decided from what this interaction has actually done: in place only while its original response is
        # unused or is the pressed private screen itself (the post's deferred update). Once a public post or a
        # private notice became the original response, the screen goes as a new private message.
        here = not confirm and replies.on_private_screen(it)
        if posted and not here:
            if await replies.private(it, body, view, log_failure=False, **fields) is None:
                raise RuntimeError("No private response")
            return status
        if confirm:
            if await confirmation.deliver(it, body, view, late=result.status == "replayed", **fields) is None:
                raise RuntimeError("Private confirmation failed")
            return status
        if await _answer(it, body, view, replace_prompt=here, log_failure=False, **fields) is None:
            raise RuntimeError("No private response")
        return status

    return await replies.committed(it, send(), number=result.tests[0] if result.tests else None,
                                   stage="send" if public or announce else "private")


async def _confirmed(it, result, viewer, lang, redraw, channel):
    """A confirmed change the table is told about, asked from a screen: one private screen and one post. The question
    becomes the outcome above the screen as it is now; then the table's post is made, exactly once, whatever became
    of the private answer (refused, timed out, or the screen not drawn)."""
    shown = False
    try:
        text = _lines(it, result, viewer, "private", lang)
        screen, view = redraw(it, result)
        body = "\n".join(filter(None, (text, screen)))
        shown = await confirmation.deliver(it, body, view) is not None
    except Exception:
        log.exception("Private answer failed for committed request %s", it.id)
    status = await _publish(it, result, viewer, lang, confirmed=True, body=channel, receipt_shown=shown)
    if not shown and status != delivery.Status.SAVED:
        raise RuntimeError("Private confirmation failed")
    return status


async def perform(it: discord.Interaction, action: Action, write: Writer, *, expect: Expect = Expect(),
                  preview: action_preview.Preview | None = None, confirm: Button | None = None,
                  public: bool = False, redraw: Redraw | None = None, announce: bool = False,
                  ask: confirmation.Ask | None = None, after=None, reopened=False, form_id=None,
                  defer_private=False, campaign=None, continuation=None) -> Outcome:
    """Commands, components and forms all use the interaction as the request.

    The target is a selection. The runner checks its owner and channel under lock.
    A confirmation with no surviving preview can only recover an existing receipt.
    An optional continuation routes live Confirm through the same coordinator as a recovered press.
    A question is always stored. With `ask` it can also be rebuilt (engine/discord/confirm.py).
    """
    if confirm is not None and not await confirmation.prompt_answers(it, confirm):
        return None
    if defer_private:
        await replies.defer_private(it)
    # A separate sheet outbox owns its own destination. Pre-binding that request
    # would silently route ordinary outbox rows to private delivery.
    if builds.current.get() and not (action.kind == "step" and GAME.uses("step_entry")):
        announce = False
    if (public or announce) and not GAME.facilities.outbox:
        _destination(it)
    path = it.client.db_path
    if confirm and ask and ask.danger and not controls.on_message(it, confirm.encode()):
        # A late delivery may already see the next screen. A receipt is safe to report, never to act on.
        with get_conn(path) as tx:
            saved = actions.answered(tx, confirm)
        if saved:
            await confirmation.closed(it, saved, replies.language(path, it))
            return saved
        await confirmation.report_end(it, confirm)
        return None
    request = Request(str(it.id), _owner(it, action.character), str(it.channel_id), action, expect,
                      campaign=campaign, in_place=campaign is None and GAME.commands.cast_actions)
    run = partial(actions.run, path, request, write, confirm=confirm, preview=preview)
    result = receipts.submit_form(path, request.request, form_id, run) if form_id and not confirm else run()
    if result.status in ("done", "replayed"):
        # A second answer may arrive after another question took the first one's place.
        # A restored button may outlive its stored terms. Never read today's sheet for a former GM.
        if result.status == "replayed" and (campaign is not None or confirm and confirm.kind in ("delete", "gm")):
            await confirmation.closed(it, result, replies.language(path, it))
        else:
            unlinked = False
            if campaign is not None and announce:
                # Only announce a scoped change at its own table. guard_link binds each part to this destination.
                with get_conn(path) as tx:
                    link = linked_channel(tx, it.channel_id)
                    announce = bool(link and link[0] == campaign)
                    unlinked = not announce
            receipt = (campaign_screen.screen().words.get("posted_in")
                       if unlinked and result.announcements and GAME.commands.campaign_screen else None)
            await present(it, result, action.character, public=public, confirm=confirm, redraw=redraw,
                          announce=announce, unlinked=unlinked and not receipt,
                          attach_report=bool(ask and ask.terms.get("attach_report")))
            if result.announcements:
                await announcements(it, result, receipt=receipt)
            if after and result.status == "done" and not builds.current.get():
                await after(it, result)
        return result
    lang = replies.language(path, it)
    if result.status == "cancelled":
        await confirmation.closed(it, result, lang)
    elif result.status == "needs":
        resume = continuation or partial(
            perform, action=action, write=write, expect=expect, preview=preview,
            public=public, redraw=redraw, announce=announce, ask=ask, after=after,
            defer_private=defer_private, campaign=campaign)
        await ask_confirmation(it, result, lang, resume, ask=ask, confirm=confirm, reopened=reopened)
    else:  # "refused", the runner's only other status
        delivery.record(it).status = delivery.Status.REFUSED
        if builds.current.get():
            lang = replies.presser_language(path, it)
        closed = Outcome("refused", "unavailable") if isinstance(result.why, Msg) else result
        if confirm and confirmation.already_dismissed(it, confirm, closed):
            await confirmation.report_end(it, confirm, fallback=result)
            return result
        if confirm and preview is None:
            body = render("action_again", lang)
        else:
            viewer = _viewer(path, request.actor, action.character)
            body = _lines(it, result, viewer, "refusal", lang) or reason(result.why, lang)
        if draft := delivery.record(it).draft:
            if result.why == "not_yours":
                await replies.refuse(it, "not_yours", hidden=True)
                return result
            if result.why == "out_of_date":
                await draft.current(it, body)
            else:
                await draft.blocked(it, header=body)
            return result
        if builds.current.get():
            await replies.private(it, body)
            return result
        view, fields = None, {}
        if ask and ask.stale_key and result.why == "out_of_date":
            body = render(ask.stale_key, lang)
        if result.why in ("out_of_date", "remove_changed", "editor_changed") and redraw:
            screen, view = redraw(it, result)
            if getattr(view, "selection_changed", False) and getattr(view, "stale_change", ""):
                body = view.stale_change + "\n" + screen
            elif (view is None and screen == render("action_gone", lang)
                    or getattr(view, "selection_changed", False)):
                body = screen  # the redraw already explains what changed and how to proceed
            else:
                body = "\n".join(filter(None, (body, screen)))
        elif confirm is not None and redraw and any(t.startswith("row:") for t in result.redraw):
            # The writer has identified the current row, even if the original selection moved.
            screen, view = redraw(it, result)
            body = "\n".join(filter(None, (body, screen)))
        elif confirm is not None and (screen := confirmation.back(it, ask)):
            # It replaced a screen: that screen comes back with the reason, so no one is left without one.
            text, view, fields = screen
            body = text if text == body or text.startswith(body + "\n") else body + "\n" + text
        if ask and ask.terms.get("attach_report"):
            body = fit_report(body, fields)
        # A question that can no longer be confirmed says why in its own place, so no live Confirm is left behind.
        if confirm:
            await confirmation.deliver(it, body, view, **fields)
        else:
            await _answer(it, body, view, replace_prompt=bool(ask and ask.stale_key and ask.in_place and view), **fields)
    return result
