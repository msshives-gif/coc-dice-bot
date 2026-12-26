"""Restore a menu's stored defaults after opening a form, so Esc leaves the same pick usable.

A shared card includes the controls in its attribution edit. Other live screens use a
controls-only edit. Both check ownership under the lock for the message being edited.
"""
from __future__ import annotations

import logging

import discord

from engine.discord import delivery, replies

log = logging.getLogger(__name__)

SELECTS = frozenset(t.value for t in (discord.ComponentType.select, discord.ComponentType.user_select,
                                      discord.ComponentType.role_select, discord.ComponentType.mentionable_select,
                                      discord.ComponentType.channel_select))


def is_menu(it) -> bool:
    """A pick in a menu on a message (not a button, not a form's own menu)."""
    data = getattr(it, "data", None) or {}
    return (getattr(it, "type", None) is discord.InteractionType.component and data.get("component_type") in SELECTS
            and getattr(getattr(it, "message", None), "id", None) is not None)


def hosts(owner, view):
    """A joined view wraps its parts' callbacks. Resume can also send one such part on its own."""
    return owner is not None and view is not None and (
        owner is view or getattr(owner, "joined", None) is view or getattr(view, "joined", None) is owner)


def _tracked(it):
    store = getattr(getattr(it.client, "_connection", None), "_view_store", None)
    return getattr(store, "_synced_message_views", {}).get(it.message.id)


def current(it, view) -> bool:
    """Old dispatch entries can survive a clear. Require the live view tracked for this exact message."""
    if view is None or view.is_finished() or getattr(view, "_superseded", False):
        return False
    if not delivery.record(it).form or not is_menu(it) or _tracked(it) is not view:
        return False
    custom = it.data.get("custom_id")
    return any(item.type.value == it.data["component_type"] and item.custom_id == custom
               for item in view.walk_children())


async def redraw(it, owner):
    """A form has already answered the pick. Never use a second interaction response."""
    if owner is None or getattr(owner, "build_card", None) or not is_menu(it):
        return
    try:
        async with replies.host_lock(it):
            view = _tracked(it)
            if not hosts(owner, view) or not current(it, view):
                return
            if not it.message.flags.ephemeral:
                await it.message.edit(view=view)
                return
            try:
                await it.followup.edit_message(it.message.id, view=view)
            except discord.HTTPException:
                log.info("Interaction %s: the menu's private message could not be edited by id; "
                         "trying the original response", it.id)
                if current(it, view):
                    await it.edit_original_response(view=view)
    except (discord.HTTPException, OSError):
        log.warning("Interaction %s: the menu could not be drawn again; it may still show the entry picked",
                    it.id, exc_info=True)
