"""Admit current controls and recover only the shared screens the game uses."""
from __future__ import annotations

import asyncio
import logging

import discord

from engine.config import GAME
from engine.discord import announcer, controls, picker, replies, roll_posts, rolls, sheets
from engine.discord.interactions import cancel, perform
from engine.table.confirmation import Button
from engine.table.contracts import Change
from engine.table.records import Action
from engine.storage.generation import MARKER
from engine.text.i18n import render

_TASKS = set()
_ROLL_DECISIONS = ("start_test", "answer", "answer_p")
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
        handled = bot.screen_press and bot.screen_press(bot, it)
        if not handled and bot.dead_press:
            bot.dead_press(bot, it)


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


async def _decision(it, custom):
    try:
        button = Button.decode("c" + custom[1:])
    except ValueError:
        return await _gone(it)
    if button.target and button.target >= 2**63:
        return await _gone(it)
    if custom.startswith("x:"):
        return await cancel(it, button)
    if button.kind in _ROLL_DECISIONS:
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


def catch(bot, it):
    """Route a dead control after admission."""
    kind = getattr(it, "type", None)
    if kind not in (discord.InteractionType.component, discord.InteractionType.modal_submit):
        return False
    custom = (it.data or {}).get("custom_id", "")
    if "roll_screens" in GAME.operations and custom.startswith(roll_posts.PREFIX):
        if kind is discord.InteractionType.component and it.data.get("component_type") == 2:
            handler = _recover(it, rolls.press, custom)
        else:
            handler = _recover(it, _gone)
    elif "roll_screens" in GAME.operations and kind is discord.InteractionType.modal_submit and custom.startswith(rolls.FORM):
        handler = _recover(it, rolls.recover)
    elif "pick_screens" in GAME.operations and custom.startswith("screen:jpick:"):
        handler = _recover(it, picker.restore, custom)
    elif "sheet_screens" in GAME.operations and custom.startswith(tuple(f"screen:j{key}:" for key in sheets.SCREENS)):
        handler = _recover(it, sheets.restore, custom)
    elif kind is discord.InteractionType.component and custom.startswith(("c:", "x:")):
        operation = "roll_screens" if custom.split(":", 2)[1] in _ROLL_DECISIONS else "sheet_screens"
        if operation not in GAME.operations:
            return False
        handler = _recover(it, _decision, custom)
    elif bot.dead_press:
        return False
    else:
        handler = _recover(it, _gone)
    _schedule(handler)
    return True
