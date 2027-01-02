"""Confirmation before one screen action and shared delivery for stored decisions.

A shared screen that asks names itself, an asker registered here with `asks`, and gives the terms of its question
as plain data (`Ask`). The question is drawn by engine/discord/interactions.py::ask_confirmation: in place of the
private screen that was pressed when the asker can put that screen back, otherwise as a new private message. Its
terms are stored (engine/table/prompts.py), so after a restart the asker's `again` answers the Confirm as the live
button would, and the runner compares the terms with the fingerprint the button carries. Cancel is recorded for good
and puts the asking screen back as it is now (the asker's `back`). A press of a question already settled (a late or
second press) is answered privately and never draws over the message that answered it first.

A game's own confirmation not yet on this one draws its two buttons with `buttons`, so both look and read the same
(the callers: docs/code/restart.md, "Confirmations").
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import NamedTuple

import discord

from engine.discord.registry import PerGame
from engine.storage import builds
from engine.config import GAME
from engine.launch import logger
from engine.discord import announcer, delivery, replies
from engine.discord.controls import bare, on_message
from engine.game import SCREENS
from engine.table import audience, prompts
from engine.table.confirmation import Button
from engine.text.i18n import render

log = logger(__name__)
TIMEOUT = 30 * 60  # a question's own deadline (engine/table/action_preview.py::Context.confirmation)


class Asker(NamedTuple):
    screen: str                  # its opt-in (engine/game.py::SCREENS): a game without it never routes here
    again: Callable              # async (interaction, button, stored question or None): a Confirm, no live view
    # (interaction, terms) -> (text, view) or (text, view, fields): the asking screen as it is now, with any other
    # message fields it needs (a card), for Cancel and for a question that can no longer be confirmed
    back: Callable | None


ASKERS: dict[str, Asker] = {}  # In a universal process only engine screens register here.
_game_askers = PerGame(dict)


def lookup(name: str) -> Asker | None:
    local = _game_askers.get(ASKERS)
    return local.get(name) if name in local else ASKERS.get(name)


def asks(name: str, screen: str, again: Callable, back: Callable | None = None, *, shared=False) -> None:
    """Register a screen that asks for confirmations. A stored question names it, so the name is stored for good."""
    # Engine modules run once, even if first imported inside a game's startup.
    if not shared and (getattr(again, "__module__", "") or "").startswith("engine."):
        raise ValueError(f"Engine asker {name!r} must be registered with shared=True")
    target = ASKERS if shared else _game_askers.get(ASKERS)
    clash = shared and any(name in entries for entries in _game_askers.by_game.values())
    if name in ASKERS or name in target or clash or screen not in SCREENS:
        raise ValueError(f"Cannot register the asker {name!r} for {screen!r}")
    target[name] = Asker(screen, again, back)


@dataclass(frozen=True)
class Ask:
    """What a screen tells the confirmation about its question."""
    asker: str                   # who answers it with no live view
    terms: dict = field(default_factory=dict)   # what the asker needs to ask again, as plain JSON
    danger: bool = False         # a destructive action (a deletion, a removal): its Confirm is red
    in_place: bool = False       # asked from a private screen the asker can put back: the question replaces it
    stale_key: str = ""         # redraw the original private screen on stale input
    what: str = ""               # what it is about, in the asker's words (a section, a place): for the proof only
    attach_overflow: bool = False  # keep the full question on the same message as its controls

    def stored(self):
        return prompts.Asked(self.asker, self.terms, self.in_place)


def identity(parts, ask: Ask | None) -> dict:
    """What a question confirms, as plain words, the same on both its buttons: the action and offer, the reasons
    the game gave, an answer to an invitation or an ordinary start, and what the asker says it is about. The proof's
    five-ways check tells questions apart by it (tools/proof/driver.py)."""
    action = parts.action
    return dict(asker=ask.asker if ask else "", kind=action.kind, offer=action.offer,
                reasons="+".join(parts.need.reasons), invitation=isinstance(action.contest, int),
                what=ask.what if ask else "")


class Option(NamedTuple):
    key: str
    label: str
    style: discord.ButtonStyle
    emoji: str | None = None
    withdraws: bool = False


def pair(yes, no, *, danger=False, emoji=None, kind=None):
    style = discord.ButtonStyle.success if kind == "commit" else discord.ButtonStyle.primary
    if danger or kind == "discard":
        style = discord.ButtonStyle.danger
    return (Option("confirm", yes, style, emoji),
            Option("cancel", no, discord.ButtonStyle.secondary, withdraws=True))


def buttons(yes: str, no: str, *, danger: bool = False, emoji: str | None = None, codes=(None, None),
            row: int | None = None, kind=None) -> tuple[discord.ui.Button, discord.ui.Button]:
    """Draw the same pair on every confirmation."""
    return tuple(discord.ui.Button(label=item.label, style=item.style, emoji=item.emoji, custom_id=code, row=row)
                 for item, code in zip(pair(yes, no, danger=danger, emoji=emoji, kind=kind), codes, strict=True))


class TermsChanged(Exception):
    """Unwind the host's claim before drawing a fresh quote."""


def digest(terms):
    """Bind a hosted action to its displayed terms, including the host's revision."""
    data = json.dumps(terms, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()[:24]


@dataclass(frozen=True)
class Guard:
    """A pinned action on a host that already handles admission, single use and recovery.

    Build from the read displayed on this copy. Inside the host's answer transaction,
    require the terms from the write read. A restart must display a new copy first.
    """
    quote: str
    accept: discord.ui.Button
    cancel: discord.ui.Button | None

    def require(self, current):
        if self.quote != digest(current):
            raise TermsChanged


def guarded(terms, yes, *, cancel=None, emoji=None, row=0):
    """One positive action, or the danger pair when there is a cost to confirm."""
    if cancel is None:
        accept = discord.ui.Button(label=yes, style=discord.ButtonStyle.success, emoji=emoji, row=row)
        back = None
    else:
        accept, back = buttons(yes, cancel, danger=True, emoji=emoji, row=row)
    quote = digest(terms)
    # Preserve the random suffix so two copies of even an identical quote remain distinct.
    accept.custom_id = quote + accept.custom_id
    return Guard(quote, accept, back)


class Decision(announcer.View):
    """Only the live view holds typed input. The button binds the complete action; the stored question brings the
    input back after a restart."""

    def __init__(self, parts, lang, answer, *, ask: Ask | None = None):
        super().__init__(timeout=TIMEOUT)
        # The runner checks even thread destinations after looking up the receipt.
        self.post_channel_id = None
        # Even a callback without a restart presenter needs a durable open question.
        self.asked = (ask or Ask("")).stored()
        self.button = prompts.for_screen(Button.shown(parts), self.asked)
        code = self.button.encode()
        # Ask.danger also checks that a late press still belongs to the post.
        # A colour declaration never changes that check, except a declared step discard, which sets both.
        kind = GAME.confirmation_kind(parts.action, parts.need)
        yes, no = buttons(render("action_confirm", lang), render("action_cancel", lang),
                          danger=bool(ask and ask.danger and kind is None), kind=kind, codes=(code, "x" + code[1:]))
        yes.callback = partial(answer, confirm=self.button)
        no.callback = partial(cancel, button=self.button, ask=ask)
        self.asks = identity(parts, ask)
        self.add_item(yes)
        self.add_item(no)

    async def on_error(self, interaction, error, item):
        await replies.reply_error(interaction, error, interaction.client.db_path)


async def prompt_answers(it, button) -> bool:
    """A pending confirmation answers only the person it was drawn for, in its channel: the live and the recovered
    Confirm and Cancel, of every screen, the same way. It is a private control, so a stranger learns nothing of
    it. The runner still compares the actor and channel under its lock."""
    if press := builds.current.get():
        return (button.actor, button.channel) == (press.build.owner, press.build.channel)
    return await replies.admit(it, audience.ACTOR, audience.About(channel=button.channel, actor=button.actor,
                                                                  private=True), channel=True)


def settled(status, reason, lang):
    """Both storage models report the same settlements."""
    if status == "stale" and reason in ("archived", "deleted"):
        return render("retire_confirm_" + reason, lang)
    if reason == "editor_changed":
        key = "screen_stale"
    elif reason == "remove_changed" and status in ("stale", "refused"):
        key = "sheets_remove_changed"
    elif reason == "replaced" and status in ("stale", "cancelled", "refused"):
        key = "action_replaced"
    elif status in ("withdrawn", "cancelled"):
        key = "action_already_cancelled"
    elif status in ("answered", "done", "replayed"):
        key = "action_already"
    else:
        key = "action_expired" if reason == "expired" else "action_gone"
    return render(key, lang)


async def closed(it, outcome, lang):
    why = outcome.ended if isinstance(outcome, prompts.Asked) else outcome.why
    return await deliver(it, settled(outcome.status, why, lang), late=True)


def already_dismissed(it, button, result):
    """A refusal can race a sweep or another press. Only the winner can put the screen back."""
    if result.why not in ("expired", "unavailable", "remove_changed", "editor_changed"):
        return False
    return not prompts.retire(it.client.db_path, button, str(it.user.id), reason=result.why)


async def ended(it, button, asked, lang):
    """Only the exact question still on its post may get its screen back after a sweep."""
    if (asked.status == "stale" and asked.ended == "expired" and asked.in_place
            and (on_message(it, button.encode()) or on_message(it, "x" + button.encode()[1:]))
            and prompts.acknowledge_sweep(it.client.db_path, button)):
        if screen := back(it, asked):
            body = "\n".join(filter(None, (settled(asked.status, asked.ended, lang), screen[0])))
            return await deliver(it, body, screen[1], **screen[2])
    return await closed(it, asked, lang)


async def report_end(it, button, *, fallback=None):
    """A stale question has no receipt. Its original reason survives even if its buttons are gone."""
    path = it.client.db_path
    lang = replies.language(path, it)
    try:
        asked = prompts.recall(path, button)
    except prompts.Unreadable:
        await replies.private(it, render("control_newer", lang))
    else:
        if asked and asked.status != "open":
            await ended(it, button, asked, lang)
        elif fallback is not None:
            await closed(it, fallback, lang)
        else:
            await replies.refuse(it, "gone", path)


def _screen_pair(it):
    code = bare((getattr(it, "data", None) or {}).get("custom_id", ""))
    def question(value):
        prefix, _, rest = value.partition(":")
        if prefix in ("c", "x") or (prefix.startswith("rv") and prefix[2:].isdigit()):
            return rest
    return lambda other: bool(question(code)) and question(code) == question(other)


async def deliver(it, text, view=None, *, late=False, mine=None, host=None, standalone=True, cancelled=None,
                  **fields):
    """A committed answer or replacement. Only a private standalone prompt can be replaced.
    An edit of a host carries controls only. No delivery failure can undo or suppress publication."""
    if builds.current.get() and not late and view:
        return await replies.edit_private(it, text, view, **fields)
    if late:  # The message may already hold the next question. Never send a second set of controls.
        return await _send(it, text, None, fields)
    if delivery.record(it).leave_source:
        return await _send(it, text, view, fields)
    message = getattr(it, "message", None)
    mine = mine or _screen_pair(it)

    def belongs(item):
        return mine(bare(getattr(item, "custom_id", None) or ""))

    items = [b for row in getattr(message, "components", ()) or () for b in getattr(row, "children", ())]
    private = getattr(getattr(message, "flags", None), "ephemeral", False) is True
    alone = (standalone and private and not getattr(message, "embeds", None)
             and all(map(belongs, items)) and (host is None or all(map(belongs, host.children))))
    if alone and delivery.record(it).original != "message":
        for _ in range(2 if cancelled else 1):
            try:
                async with replies.host_lock(it):
                    sent = await replies.edit_private(it, text, view, log_failure=False, **fields)
                if sent is not None:
                    return sent
            except Exception:
                log.warning("Could not replace prompt for request %s", it.id, exc_info=True)
        log.warning("Could not edit private prompt for request %s, sending anew", it.id)
        if cancelled:
            text = render("action_ignore", cancelled) + "\n" + text
    elif host is not None or any(map(belongs, items)):
        try:
            if host is None:
                # Recovered components are for serialization only. Registering inert callbacks
                # would swallow the next press instead of routing it back through recovery.
                host = announcer.View.from_message(message)
                host.stop()
            for item in host.children:
                if belongs(item):
                    item.disabled = True
            await it.response.edit_message(view=host)
            delivery.not_an_answer(it)
        except Exception:
            log.warning("Could not disable settled controls for request %s", it.id, exc_info=True)
    return await _send(it, text, view, fields)


async def _send(it, text, view, fields):
    fields = {k: v for k, v in fields.items() if v is not None}
    sent = await _private(it, text, view, fields)
    if sent is None:
        sent = await _private(it, text, view, fields)
    if sent is None:
        log.warning("Private answer undelivered for request %s", it.id)
    return sent


async def _private(it, text, view, fields):
    try:
        return await replies.private(it, text, view, log_failure=False, **fields)
    except Exception:
        log.warning("Could not answer request %s privately", it.id, exc_info=True)


def back(it, ask):
    """The screen the question replaced, as it is now, as (text, view, fields); None when it replaced none, the game
    lacks the screen, or it no longer exists."""
    asker = lookup(ask.asker) if ask and ask.in_place else None
    if asker is None or asker.back is None or not GAME.uses(asker.screen):
        return None
    try:
        screen = asker.back(it, ask.terms)
    except Exception:
        log.exception("Could not redraw the screen behind prompt %s", it.id)
        return None
    if not screen or screen[1] is None:
        return None
    return (*screen, {}) if len(screen) == 2 else tuple(screen)


async def cancel(it, button, ask: Ask | None = None):
    """Cancel for good: the prompt can no longer be confirmed, from any copy, before or after a restart."""
    if not await prompt_answers(it, button):
        return None
    if not on_message(it, "x" + button.encode()[1:]):
        # A later screen can already have replaced the question. Report its end without withdrawing anything.
        return await report_end(it, button)
    path = it.client.db_path
    lang = replies.language(path, it)
    done = prompts.cancel(path, str(it.id), button)
    if done is not None:
        if done.why == "expired":
            return await report_end(it, button, fallback=done)
        return await closed(it, done, lang)
    text, view, fields = render("action_cancelled", lang), None, {}
    if screen := back(it, ask):
        text, view, fields = text + "\n" + screen[0], screen[1], screen[2]
    return await deliver(it, text, view, cancelled=lang, **fields)
