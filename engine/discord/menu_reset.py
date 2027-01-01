"""Restore a menu's stored defaults after opening a form, so Esc leaves the same pick usable; give a view's menus
new IDs before the same view is sent again (renew).

A shared card includes the controls in its attribution edit. Other live screens use a
controls-only edit. Both check ownership under the lock for the message being edited.
"""
from __future__ import annotations

from contextlib import contextmanager
import logging
from secrets import token_hex

import discord

from engine.discord import controls, delivery, replies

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
    connection = getattr(getattr(it, "client", None), "_connection", None)
    store = getattr(connection, "_view_store", None)
    return getattr(store, "_synced_message_views", {}).get(it.message.id)


def _inactive(view):
    if view is None:
        return "no tracked view"
    if view.is_finished():
        return "view is finished"
    if getattr(view, "_superseded", False):
        return "view is superseded"


def live_host(it):
    """Old dispatch entries can survive a clear. Require a live view tracked for this exact message."""
    view = _tracked(it)
    if not _inactive(view):
        return view


def dispatch_id(it, custom):
    """An edit with a lost response may have reached Discord. Both IDs name the same live menu."""
    view = live_host(it) if is_menu(it) else None
    if pending := getattr(view, "_pending_menu", None):
        snapshot, key, old = pending
        # Any successful re-registration of this view replaces its dispatch snapshot.
        if view._snapshot is snapshot and key == (it.message.id, it.data["component_type"], custom):
            return old
    return custom


def _uncertain(it, view, item, sent):
    if _inactive(view):
        return
    message = it.message.id
    # Message.edit drops tracking before sending, unlike a private webhook. Under the
    # message lock, restore it only if this very item still owns the dispatch key.
    if not it.message.flags.ephemeral and _tracked(it) is None:
        store = it.client._connection._view_store
        if store._views.get(message, {}).get((item.type.value, item.custom_id)) is item:
            store.add_view(view, message)
    if live_host(it) is view:
        view._pending_menu = (view._snapshot, (message, item.type.value, sent), item.custom_id)


def skipped(it, reason):
    if is_menu(it) and delivery.record(it).form:
        log.info("Interaction %s: menu reset skipped: %s", it.id, reason)


def _failed(it):
    log.warning("Interaction %s: the menu could not be drawn again; it may still show the entry picked",
                it.id, exc_info=True)


def _picked(it, view):
    if not is_menu(it) or not delivery.record(it).form:
        return None
    tracked = _tracked(it)
    if reason := _inactive(tracked):
        skipped(it, reason)
        return None
    if tracked is not view:
        skipped(it, "tracked view is not the owner")
        return None
    custom = it.data.get("custom_id")
    # Gateway admission strips the generation stamp before the callback runs.
    for item in view.walk_children():
        if custom and item.type.value == it.data["component_type"] and custom in (
                item.custom_id, controls.bare(item.custom_id)):
            return item
    log.warning("Interaction %s: menu reset skipped: no item matches picked id %r; item ids %r",
                it.id, custom, [getattr(item, "custom_id", None) for item in view.walk_children()])


def fresh(custom, nonce=None):
    """The same ID with a new random suffix, or None when it ends in none."""
    bare = controls.bare(custom)
    # Screen routes can mark the first hex digit and the suffix length. Keep both.
    suffix = bare.rsplit(":", 1)[-1]
    if not 12 <= len(suffix) <= 32 or suffix.strip("0123456789abcdef"):
        return None
    size = len(suffix) - int(bare.startswith("screen:"))
    return custom[:-size] + (nonce or token_hex(16))[:size]


def renew(view):
    """Before the same view is sent again: every menu on it gets a new ID, since a client keeps a menu's pick while
    its ID is unchanged and sends nothing when that entry is picked again."""
    for item in view.walk_children():
        if item.type.value in SELECTS and (new := fresh(item.custom_id)):
            if (ids := getattr(view, "build_ids", None)) and controls.bare(item.custom_id) in ids:
                ids[controls.bare(new)] = ids.pop(controls.bare(item.custom_id))
            item.custom_id = new


@contextmanager
def renewed(view):
    """renew for the edit inside: if it fails, every ID is put back, since the message and discord.py's store still
    hold the old ones (a later reset must still find the menu its pick names)."""
    before = [(item, item.custom_id) for item in view.walk_children()]
    ids = getattr(view, "build_ids", None)
    saved = dict(ids) if ids else None
    renew(view)
    try:
        yield
    except BaseException:
        for item, custom in before:
            item.custom_id = custom
        if saved is not None:
            ids.clear()
            ids.update(saved)
        raise


@contextmanager
def reset(it, view, *, nonce=None):
    """Under the host lock, give just the picked menu a new wire ID for this edit.

    discord.py stores the same view after a successful edit. Its snapshot diff removes
    the old dispatch key. On failure the store still knows the previous ID.
    """
    # A form can leave its host open for a long time. Let a step refresh live
    # notices on that same card, including when a button opened the form.
    refresh = getattr(view, "form_fields", None)
    fields = {}
    if refresh and getattr(it.message, "embeds", None):
        try:
            fields = refresh(it.message)
        except Exception:
            # The form already reached the user. Still reset the menu and credit the press.
            log.exception("Interaction %s: could not refresh the form's host", getattr(it, "id", None))
    item = _picked(it, view)
    if item is None:
        yield fields
        return
    old = item.custom_id
    new = fresh(old, nonce)
    if new is None:
        log.warning("Interaction %s: menu reset skipped: expected a random hex suffix in %r", it.id,
                    controls.bare(old))
        yield {}
        return
    bare = controls.bare(old)
    item.custom_id = new
    try:
        yield {"view": view, **fields}
    except BaseException as error:
        item.custom_id = old
        if getattr(view, "build_card", None):
            _failed(it)
        if isinstance(error, OSError) or isinstance(error, discord.HTTPException) and (
                error.status == 408 or error.status >= 500):
            _uncertain(it, view, item, new)
        raise
    view._pending_menu = None
    if ids := getattr(view, "build_ids", None):
        ids[controls.bare(new)] = ids.pop(bare)


async def redraw(it, owner):
    """A form has already answered the pick. Never use a second interaction response."""
    if getattr(owner, "build_card", None) or not (is_menu(it) or getattr(owner, "form_fields", None)):
        return
    if getattr(getattr(it, "message", None), "id", None) is None:
        return
    try:
        async with replies.host_lock(it):
            view = _tracked(it)
            if not hosts(owner, view):
                skipped(it, _inactive(view) or "tracked view is not the owner")
                return
            # The fallback retries the same edit even if the first response was lost.
            nonce = token_hex(16)
            try:
                with reset(it, view, nonce=nonce) as fields:
                    if not fields:
                        return
                    if not it.message.flags.ephemeral:
                        await it.message.edit(**fields)
                        return
                    await it.followup.edit_message(it.message.id, **fields)
            except discord.HTTPException:
                if not it.message.flags.ephemeral:
                    raise
                log.info("Interaction %s: the menu's private message could not be edited by id; "
                         "trying the original response", it.id)
                with reset(it, view, nonce=nonce) as fields:
                    if fields:
                        await it.edit_original_response(**fields)
    except (discord.HTTPException, OSError):
        _failed(it)
