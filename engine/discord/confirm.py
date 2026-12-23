"""The one confirmation: the question a screen asks before a write, its Confirm and Cancel, and how both answer
when pressed with no live view (after a restart).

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

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import NamedTuple

import discord

from engine.config import GAME
from engine.discord import announcer, replies
from engine.game import SCREENS
from engine.table import audience, prompts
from engine.table.confirmation import Button
from engine.text.i18n import render

log = logging.getLogger(GAME.logger_name(__name__))
TIMEOUT = 30 * 60  # a question's own deadline (engine/table/actions.py::Context.confirmation)


class Asker(NamedTuple):
    screen: str                  # its opt-in (engine/game.py::SCREENS): a game without it never routes here
    again: Callable              # async (interaction, button, stored question or None): a Confirm, no live view
    # (interaction, terms) -> (text, view) or (text, view, fields): the asking screen as it is now, with any other
    # message fields it needs (a card), for Cancel and for a question that can no longer be confirmed
    back: Callable | None


ASKERS: dict[str, Asker] = {}


def asks(name: str, screen: str, again: Callable, back: Callable | None = None) -> None:
    """Register a screen that asks for confirmations. A stored question names it, so the name is stored for good."""
    if name in ASKERS or screen not in SCREENS:
        raise ValueError(f"Cannot register the asker {name!r} for {screen!r}")
    ASKERS[name] = Asker(screen, again, back)


@dataclass(frozen=True)
class Ask:
    """What a screen tells the confirmation about its question."""
    asker: str                   # who answers it with no live view
    terms: dict = field(default_factory=dict)   # what the asker needs to ask again, as plain JSON
    danger: bool = False         # a destructive action (a deletion, a removal): its Confirm is red
    in_place: bool = False       # asked from a private screen the asker can put back: the question replaces it
    what: str = ""               # what it is about, in the asker's words (a section, a place): for the proof only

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


def buttons(yes: str, no: str, *, danger: bool = False, emoji: str | None = None, codes=(None, None),
            row: int | None = None) -> tuple[discord.ui.Button, discord.ui.Button]:
    """The two buttons of every confirmation: Confirm first, red for a destructive action, then Cancel."""
    style = discord.ButtonStyle.danger if danger else discord.ButtonStyle.primary
    confirm = discord.ui.Button(label=yes, style=style, emoji=emoji, custom_id=codes[0], row=row)
    cancel = discord.ui.Button(label=no, custom_id=codes[1], row=row)
    return confirm, cancel


class Decision(announcer.View):
    """Only the live view holds typed input. The button binds the complete action; the stored question brings the
    input back after a restart."""

    def __init__(self, parts, lang, answer, *, ask: Ask | None = None):
        super().__init__(timeout=TIMEOUT)
        # The runner checks even thread destinations after looking up the receipt.
        self.post_channel_id = None
        self.button = Button.shown(parts)
        code = self.button.encode()
        yes, no = buttons(render("action_confirm", lang), render("action_cancel", lang),
                          danger=bool(ask and ask.danger), codes=(code, "x" + code[1:]))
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
    return await replies.admit(it, audience.ACTOR, audience.About(channel=button.channel, actor=button.actor,
                                                                  private=True), channel=True)


_SETTLED = {"cancelled": "action_already_cancelled", "replaced": "action_replaced"}


async def closed(it, outcome, lang):
    """A Confirm or Cancel of a question already settled: say how, privately. The message pressed may already show
    what answered it first (the restored screen, the outcome), so this never draws over it."""
    key = _SETTLED.get(outcome.why, "action_already_cancelled") if outcome.status == "cancelled" else "action_already"
    return await replies.private(it, render(key, lang))


def back(it, ask):
    """The screen the question replaced, as it is now, as (text, view, fields); None when it replaced none, the game
    lacks the screen, or it no longer exists."""
    asker = ASKERS.get(ask.asker) if ask and ask.in_place else None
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
    path = it.client.db_path
    lang = replies.language(path, it)
    done = prompts.cancel(path, str(it.id), button)
    if done is not None:
        return await closed(it, done, lang)
    text, view, fields = render("action_cancelled", lang), None, {}
    if screen := back(it, ask):
        text, view, fields = text + "\n" + screen[0], screen[1], screen[2]
    for _ in range(2):
        try:
            sent = await replies.edit_private(it, text, view, log_failure=False, **fields)
            if sent is not None:
                return sent
        except Exception:
            log.exception("Could not cancel prompt for request %s", it.id)
    # The Cancel is kept, but its question is still on screen: the answer and the screen come anew, saying so.
    return await replies.private(it, render("action_ignore", lang) + "\n" + text, view, **fields)
