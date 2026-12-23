"""Admit current controls, and route a press no live view took: one registry for every shared screen.

A shared screen registers the start of its controls' IDs with the opt-in that switches it on
(`engine/game.py::SCREENS`). A press is answered by the screen whose prefix it starts with, when the game
uses that screen; an ID in the engine's namespace that this version cannot route is from a newer version
and is told so; anything else goes to the game's own `Commands.dead_press`, last.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from typing import NamedTuple

import discord

from engine.config import GAME
from engine.discord import announcer, controls, picker, replies, roll_posts, rolls, sheets
from engine.discord.interactions import cancel, perform
from engine.game import ASKED_BY, ASKERS, SCREENS
from engine.table.confirmation import Button
from engine.table.contracts import Change
from engine.table.records import Action
from engine.storage.generation import MARKER
from engine.text.i18n import render

_TASKS = set()
log = logging.getLogger(__name__)


def _schedule(handler):
    task = asyncio.create_task(handler)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def refuse(it, code):
    # Even a language preference or an announcement sweep would touch the new database.
    _schedule(replies.private(it, render(code, replies.language(None, it))))


def admit(it, *, gateway):
    """Validate before scheduling any callback or reply."""
    data = it.data or {}
    if not isinstance(data, dict):
        raise ValueError("Invalid control data")
    custom = data.get("custom_id")
    generation = controls.active
    message = getattr(it, "message", None)
    if not generation or not isinstance(custom, str) or not custom.startswith(generation.stamp):
        created = getattr(message, "created_at", None)
        if (generation and created and created > generation.started_at
                and not (isinstance(custom, str) and custom.startswith(MARKER))):
            log.error("Unstamped control on a newer message (interaction %s)", it.id)
        return False
    if controls.stamped(custom) != custom:
        raise ValueError("Invalid control ID")
    if gateway:
        if it.type is discord.InteractionType.modal_submit:
            fields = data.get("components")
            if (not isinstance(fields, list) or not all(isinstance(field, dict) for field in fields)
                    or not isinstance(data.get("resolved", {}), dict)):
                raise ValueError("Invalid form data")
        else:
            kind = data.get("component_type")
            if type(kind) is not int or kind not in (2, 3, 5, 6, 7, 8):
                raise ValueError("Invalid component type")
    return True


def dispatch_control(bot, it, *, gateway):
    data = it.data
    custom = data["custom_id"]
    if gateway:
        store = bot._connection._view_store
        if it.type is discord.InteractionType.modal_submit:
            store.dispatch_modal(custom, it, data["components"], data.get("resolved", {}))
        else:
            store.dispatch_view(data["component_type"], custom, it)
    live = _live(bot, it, custom)
    it.data = dict(data, custom_id=controls.bare(custom))
    if not live:
        catch(bot, it)


def _live(bot, it, custom):
    # discord.py schedules a live callback immediately before dispatching the event.
    # Do not race it. If the store layout changes, leave the interaction alone.
    store = getattr(bot._connection, "_view_store", None)
    if it.type is discord.InteractionType.modal_submit:
        modals = getattr(store, "_modals", None)
        return not isinstance(modals, dict) or custom in modals
    views = getattr(store, "_views", None)
    dynamic = getattr(store, "_dynamic_items", None)
    if not isinstance(views, dict) or not isinstance(dynamic, dict):
        return True
    key = (it.data.get("component_type"), custom)
    message = getattr(getattr(it, "message", None), "id", None)
    return (any(pattern.fullmatch(custom) for pattern in dynamic)
            or key in views.get(message, {}) or key in views.get(None, {}))


async def _gone(it):
    await replies.private(it, render("action_gone", replies.language(it.client.db_path, it)))


async def _newer(it):
    # A roll-back meets the buttons of the version it replaced: answer, never stay silent.
    log.info("A control this version does not route (interaction %s)", it.id)
    await replies.private(it, render("control_newer", replies.language(it.client.db_path, it)))


async def _decision(it, custom):
    try:
        button = Button.decode("c" + custom[1:])
    except ValueError:
        return await _gone(it)
    if button.target and button.target >= 2**63:
        return await _gone(it)
    # The screen that asked for the confirmation answers it (engine/game.py::ASKED_BY).
    asker = ASKED_BY.get(button.kind, ASKERS[0])
    if not GAME.uses(asker):
        return await _newer(it)
    if custom.startswith("x:"):
        return await cancel(it, button)
    if asker == "roll_post":
        return await rolls.recover(it, button)
    if button.target and not button.offer and button.number is None:
        if button.kind == "finish":
            return await sheets.finish(it, button.target, confirm=button)
        if button.kind == "delete":
            return await sheets.delete(it, button.target, confirm=button)
        if button.kind in it.client.sheet_changes:
            return await sheets.change(it, Change(button.kind, button.target, (), ""), confirm=button)

    def lost(call):
        raise RuntimeError("Missing input cannot authorize a write")

    # No preview survives a restart for a typed action. The runner still checks
    # for a committed receipt before refusing the press.
    return await perform(it, Action(button.kind, button.target), lost, confirm=button,
                         redraw=lambda it, result: sheets.redraw(it, result, character=button.target))


async def _recover(it, callback, *args):
    try:
        await announcer.run(it, callback, it, *args, control=True)
    except Exception as error:
        await replies.reply_error(it, error, it.client.db_path)


_BOTH = (discord.InteractionType.component, discord.InteractionType.modal_submit)


class Route(NamedTuple):
    prefix: str  # the start of every bare ID the screen makes
    screen: str  # its opt-in in engine/game.py::SCREENS
    answer: Callable  # async (interaction, bare ID)
    # The interactions it answers. Any other goes on to the game's own handler, or action_gone.
    takes: tuple = _BOTH


# Every ID a shared screen makes starts this way; no game may make one (tests/test_control_generation.py).
ENGINE_SHAPE = re.compile(r"(?:screen:)?j[a-z]+:|[a-z]:")
ROUTES: list[Route] = []


def register(prefix: str, screen: str, answer: Callable, takes: tuple = _BOTH) -> None:
    """A new namespace never reuses an old one. A prefix is one whole engine namespace, so no
    prefix can start another unless it repeats one; the check below says which."""
    if not ENGINE_SHAPE.fullmatch(prefix) or screen not in SCREENS:
        raise ValueError(f"Cannot route {prefix!r} for {screen!r}")
    clash = next((route.prefix for route in ROUTES
                  if route.prefix.startswith(prefix) or prefix.startswith(route.prefix)), None)
    if clash is not None:
        raise ValueError(f"{prefix!r} would shadow {clash!r}")
    ROUTES.append(Route(prefix, screen, answer, takes))


def route(custom: str) -> Route | None:
    return next((route for route in ROUTES if custom.startswith(route.prefix)), None)


async def _roll_press(it, custom):
    # Only a button may press an offer: a menu or a form carrying its ID writes nothing.
    if it.type is discord.InteractionType.component and it.data.get("component_type") == 2:
        return await rolls.press(it, custom)
    return await _gone(it)


async def _roll_form(it, custom):
    return await rolls.recover(it)


register(roll_posts.PREFIX, "roll_post", _roll_press)
register(rolls.FORM, "roll_form", _roll_form, (discord.InteractionType.modal_submit,))
register("screen:jpick:", "pick_screens", picker.restore)
# A sheet screen added without its opt-in stops the import here.
_SHEET_OPT_INS = {"list": "sheet_list", "page": "sheet_view", "rows": "sheet_view",
                  "edit": "sheet_edit", "form": "sheet_edit"}
for _key in sheets.SCREENS:
    register(f"screen:j{_key}:", _SHEET_OPT_INS[_key], sheets.restore)
register("c:", "confirm", _decision, (discord.InteractionType.component,))
register("x:", "confirm", _decision, (discord.InteractionType.component,))


def catch(bot, it):
    """Route a dead control after admission. The game's own handler comes last."""
    kind = getattr(it, "type", None)
    if kind not in (discord.InteractionType.component, discord.InteractionType.modal_submit):
        return False
    custom = (it.data or {}).get("custom_id", "")
    found = route(custom)
    if found and kind in found.takes and GAME.uses(found.screen):
        handler = _recover(it, found.answer, custom)
    elif found and kind in found.takes or not found and ENGINE_SHAPE.match(custom):
        handler = _recover(it, _newer)
    elif bot.dead_press:
        # Also a route's ID on an interaction it does not take, as before the router.
        bot.dead_press(bot, it)
        return True
    else:
        handler = _recover(it, _gone)
    _schedule(handler)
    return True
