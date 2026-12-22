"""Route dead controls for a journal installation before game-specific recovery."""
from __future__ import annotations

import asyncio

import discord

from engine.discord import announcer, replies, roll_posts, rolls, sheets
from engine.discord.interactions import cancel, perform
from engine.table.confirmation import Button
from engine.table.contracts import Change
from engine.table.records import Action
from engine.text.i18n import render

_TASKS = set()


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
    if button.kind in ("start_test", "answer", "answer_p"):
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
        await announcer.run(it, callback, it, *args)
    except Exception as error:
        await replies.reply_error(it, error, it.client.db_path)


def catch(bot, it):
    """True means a live view or the shared handler owns this press."""
    kind = getattr(it, "type", None)
    if kind not in (discord.InteractionType.component, discord.InteractionType.modal_submit):
        return False
    custom = (it.data or {}).get("custom_id", "")
    if _live(bot, it, custom):
        return True
    if custom.startswith(roll_posts.PREFIX):
        if kind is discord.InteractionType.component and it.data.get("component_type") == 2:
            handler = _recover(it, rolls.press, custom)
        else:
            handler = _recover(it, _gone)
    elif kind is discord.InteractionType.modal_submit and custom.startswith(rolls.FORM):
        handler = _recover(it, rolls.recover)
    elif custom.startswith(tuple(f"screen:j{key}:" for key in sheets.SCREENS)):
        handler = _recover(it, sheets.restore, custom)
    elif kind is discord.InteractionType.component and custom.startswith(("c:", "x:")):
        handler = _recover(it, _decision, custom)
    elif bot.dead_press:
        return False
    else:
        handler = _recover(it, _gone)
    task = asyncio.create_task(handler)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return True
