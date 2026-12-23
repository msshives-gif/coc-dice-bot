"""Run a journal action and present the committed answer to its audience."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from functools import partial

import discord

from engine.config import GAME
from engine.discord import announcer, delivery, replies
from engine.storage.connection import get_conn
from engine.table import actions, contracts
from engine.table.confirmation import Button
from engine.table.records import Action, Call, Expect, Outcome, Request, Viewer
from engine.text.i18n import Msg, localize, render

log = logging.getLogger(GAME.logger_name(__name__))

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


async def send_public(it, *args, from_private=False, **data):
    """Avoid a reply to a message that only the presser can see."""
    flags = getattr(getattr(it, "message", None), "flags", None)
    if from_private or getattr(flags, "ephemeral", False):
        if not it.response.is_done():
            try:
                await it.response.defer()
            except discord.HTTPException:
                pass
        channel = getattr(it, "channel", None)
        if hasattr(channel, "send") and str(channel.id) == str(it.channel_id):
            try:
                sent = await channel.send(*args, **data)
                delivery.shown(it)
                return sent
            except (discord.HTTPException, PermissionError):
                # The interaction may still publish where the bot cannot send.
                pass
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


async def _publish(it, outcome, viewer, lang, *, confirmed, body=None):
    body = body or _lines(it, outcome, viewer, "channel", lang)
    send = partial(send_public, it, from_private=confirmed)
    try:
        sent = await replies.send_parts(send, send, body, None, allowed_mentions=discord.AllowedMentions.none())
        if sent is None:
            raise RuntimeError("No public response")
        return
    except (discord.HTTPException, PermissionError):
        pass
    notice = (render("action_private", lang, id=outcome.tests[0]) if outcome.tests
              else render("post_private", lang))
    private = _lines(it, outcome, viewer, "private", lang)
    # Never track this as a public post.
    sent = await replies.private(it, notice + "\n" + private, allowed_mentions=discord.AllowedMentions.none(),
                                 log_failure=False)
    if sent is None:
        raise RuntimeError("Private delivery failed")


async def _answer(it, body, view=None, *, replace_prompt=False, log_failure=True):
    """In place of the private prompt or screen pressed when asked, else (or when Discord refuses the edit: the
    screen dismissed, or too old) as a new private message with the same text and controls."""
    flags = getattr(getattr(it, "message", None), "flags", None)
    # Never onto a new message this interaction's response has already become (a public post, a notice).
    if replace_prompt and getattr(flags, "ephemeral", False) and delivery.record(it).original != "message":
        return await replies.edit_private(it, body, view, log_failure=log_failure, fallback=True)
    return await replies.private(it, body, view, log_failure=log_failure)


async def _dismiss(it, body):
    """A failed prompt edit must not prevent the private answer or a public post."""
    try:
        sent = await _answer(it, body, replace_prompt=True, log_failure=False)
        if sent is not None:
            return sent
        raise RuntimeError("Confirmation edit refused")
    except Exception:
        log.exception("Could not close prompt for request %s", it.id)
    try:
        return await replies.private(it, body)
    except Exception:
        log.exception("Could not deliver private answer for request %s", it.id)


async def cancel(it, button):
    lang = replies.language(it.client.db_path, it)
    if (str(it.user.id), str(it.channel_id)) != (button.actor, button.channel):
        return await replies.private(it, render("action_gone", lang))
    with get_conn(it.client.db_path) as tx:
        done = actions.answered(tx, button)
    if done:
        return await _dismiss(it, render("action_already", lang))
    cancelled = it.client.cancelled_prompts
    cancelled.add(button)
    asyncio.get_running_loop().call_later(1801, cancelled.discard, button)
    for _ in range(2):
        try:
            sent = await replies.edit_private(it, render("action_cancelled", lang), log_failure=False)
            if sent is not None:
                return sent
        except Exception:
            log.exception("Could not cancel prompt for request %s", it.id)
    return await replies.private(it, render("action_ignore", lang))


class Decision(announcer.View):
    """Only the live view holds typed input. The button binds the complete action."""

    def __init__(self, parts, lang, answer):
        super().__init__(timeout=30 * 60)
        # The runner checks even thread destinations after looking up the receipt.
        self.post_channel_id = None
        button = Button.shown(parts)
        code = button.encode()
        yes = discord.ui.Button(label=render("action_confirm", lang), custom_id=code,
                                style=discord.ButtonStyle.primary)
        no = discord.ui.Button(label=render("action_cancel", lang), custom_id="x" + code[1:])
        yes.callback = partial(answer, confirm=button)
        no.callback = partial(cancel, button=button)
        self.add_item(yes)
        self.add_item(no)

    async def on_error(self, interaction, error, item):
        await replies.reply_error(interaction, error, interaction.client.db_path)


_REASONS = {
    "collection_full": "sheets_full",
    "sheet": "jr_sheet_denied",
    "channel": "jr_channel",
    "number": "jr_integer",
    "not_found": "jr_missing",
    "already_answered": "jr_answered",
    "starter": "jr_starter",
    "closed": "jr_closed",
    "unknown": "jr_unknown",
    "unavailable": "action_gone",
    "unsupported_authority": "action_gone",
    "expired": "action_expired",
    "out_of_date": "action_changed",
}
_ROLL_WORDING = {
    "unavailable": "jr_unavailable",
    "unsupported_authority": "jr_unavailable",
    "expired": "jr_expired",
    "out_of_date": "jr_changed",
}


def reason(why, lang, *, roll=False):
    """Only explicit catalogue messages and recognized reasons reach the player."""
    if isinstance(why, Msg):
        return localize(why, lang)
    key = _REASONS.get(why, "action_gone")
    return render(_ROLL_WORDING.get(why, key) if roll else key, lang)


def _viewer(path, actor, character):
    if character is not None:
        with get_conn(path) as tx:
            if not tx.execute("SELECT 1 FROM characters WHERE owner=? AND character_id=?",
                              (actor, character)).fetchone():
                character = None
    return Viewer(actor, character)


def _saved(result, lang):
    if result.tests:
        return render("action_test_saved", lang, id=result.tests[0])
    return render("action_saved", lang)


async def present(it, result, character, *, public=False, confirm=None, redraw=None, announce=False):
    """A committed request must never reach the pre-commit retry advice.

    With announce, the table sees what the game tells the channel about the change, whoever pressed what:
    the post goes out first, and the presser still gets the private answer with the screen.
    """
    lang = "en"
    try:
        path = it.client.db_path
        lang = replies.language(path, it)
        viewer = _viewer(path, str(it.user.id), result.made.character or character)
        if public and result.status == "done":
            if confirm:
                await _dismiss(it, _saved(result, lang))
            await _publish(it, result, viewer, lang, confirmed=bool(confirm))
            return
        posted = False
        if announce and result.status == "done":
            channel = _channel_lines(it, result, viewer, lang)
            if channel:
                if confirm:
                    await _dismiss(it, _saved(result, lang))
                await _publish(it, result, viewer, lang, confirmed=bool(confirm), body=channel)
                if redraw is None:
                    return  # a command: the post is its answer
                posted = True
        text = _lines(it, result, viewer, "private", lang)
        screen, view = redraw(it, result) if redraw else ("", None)
        body = "\n".join(filter(None, (text, screen)))
        # Decided from what this interaction has actually done: in place only while its original response is
        # unused or is the pressed private screen itself (the post's deferred update). Once a public post or a
        # private notice became the original response, the screen goes as a new private message.
        here = not confirm and replies.on_private_screen(it)
        if posted and not here:
            if await replies.private(it, body, view, log_failure=False) is None:
                raise RuntimeError("No private response")
            return
        if await _answer(it, body, view, replace_prompt=bool(confirm) or here, log_failure=False) is None:
            raise RuntimeError("No private response")
    except Exception:
        log.exception("Display failed for committed request %s", it.id)
        try:
            await replies.private(it, _saved(result, lang), log_failure=False,
                                  allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            # The original failure is already logged. The receipt remains available.
            pass


async def perform(it: discord.Interaction, action: Action, write: Writer, *, expect: Expect = Expect(),
                  preview: actions.Preview | None = None, confirm: Button | None = None,
                  public: bool = False, redraw: Redraw | None = None, announce: bool = False) -> Outcome:
    """Commands, components and forms all use the interaction as the request.

    The target is a selection. The runner checks its owner and channel under lock.
    A confirmation with no surviving preview can only recover an existing receipt.
    """
    path = it.client.db_path
    request = Request(str(it.id), str(it.user.id), str(it.channel_id), action, expect)
    cancelled = confirm and confirm in it.client.cancelled_prompts
    result = actions.run(path, request, write, confirm=confirm, preview=None if cancelled else preview)
    if result.status in ("done", "replayed"):
        await present(it, result, action.character, public=public, confirm=confirm, redraw=redraw,
                      announce=announce)
        return result
    lang = replies.language(path, it)
    if result.status == "needs":
        resume = partial(perform, action=action, write=write, expect=expect, preview=preview,
                         public=public, redraw=redraw, announce=announce)
        prompt = localize(result.need.text, lang)
        if result.why:
            prompt = reason(result.why, lang) + "\n" + prompt
        await _answer(it, prompt, Decision(result.confirmation, lang, resume), replace_prompt=bool(confirm))
    else:  # "refused", the runner's only other status
        if cancelled:
            body = render("action_cancelled", lang)
        elif confirm and preview is None:
            body = render("action_again", lang)
        else:
            viewer = _viewer(path, request.actor, action.character)
            body = _lines(it, result, viewer, "refusal", lang) or reason(result.why, lang)
        view = None
        if result.why == "out_of_date" and redraw:
            screen, view = redraw(it, result)
            body = "\n".join(filter(None, (body, screen)))
        await replies.private(it, body, view)
    return result
