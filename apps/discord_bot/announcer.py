"""Delivery belongs to the interaction that wrote the sheet, including a resumed answer."""
from __future__ import annotations

import inspect
import logging
from functools import wraps

import discord
from discord import app_commands

from cocbot.db.connection import get_conn
from cocbot.db.sheet_outbox import current, request
from cocbot.i18n import render
from cocbot.ui.pulp_text import split_message
from cocbot.ui.sheet_changes import lines

log = logging.getLogger(__name__)
# One bot process. A sweep must not race a handler that is still preparing its post.
_active = set()


def _mark(path, ids, delivery, late=False, attack=None):
    if ids:
        with get_conn(path) as conn, conn:
            conn.executemany("UPDATE sheet_outbox SET delivery=?,late=?,"
                             "attack=CASE WHEN field IN ('weapon_ammo','weapon_loaded_one') THEN ? END "
                             "WHERE id=? AND delivery='pending'",
                             ((delivery, int(late), attack, i) for i in ids))


class Receipt:
    """A snapshot. Acknowledge these IDs only after the post carrying them succeeded."""

    def __init__(self, *, iid=None, fields=None, asked=None, message=None):
        self.req = req = current.get()
        self.text, self.ids = "", []
        if not req or not req.path:
            return
        channel = getattr(getattr(message, "channel", None), "id", None)
        if channel is not None and str(channel) != req.channel:
            return  # editing a post elsewhere must not carry this interaction's changes
        with get_conn(req.path) as conn:
            rows = conn.execute("SELECT * FROM sheet_outbox WHERE interaction_id=? AND delivery=? ORDER BY id",
                                (req.key, "quiet" if req.quiet else "pending")).fetchall()
            chosen = [r for r in rows if (iid is None or r["investigator_id"] == iid)
                      and (fields is None or r["field"] in fields)]
            self.text = "\n".join(line for line, _ in lines(conn, chosen, asked=asked) if line)
            self.ids = [r["id"] for r in chosen]

    def with_text(self, text):
        return "\n".join(filter(None, (self.text, text.strip())))

    def attach(self, embed):
        if self.text:
            body = self.with_text(embed.description or "")
            if len(body) > 4096 or len(embed) + len(self.text) + 1 > 6000:
                self.ids = []  # leave a full embed intact and deliver separately
                return
            embed.description = body

    def claim(self, *, private=False, attack=None):
        if self.ids and not self.req.quiet:
            _mark(self.req.path, self.ids, "private" if private else "claimed", attack=attack)


def earlier_ammo(conn, attack):
    """Keep the original ammunition line when the same attack is edited in place."""
    req = current.get()
    if req and req.channel:
        rows = conn.execute("SELECT * FROM sheet_outbox WHERE attack=? AND channel_id=? "
                            "AND field IN ('weapon_ammo','weapon_loaded_one') ORDER BY id",
                            (attack, req.channel)).fetchall()
        return "\n".join(line for line, _ in lines(conn, rows))
    return ""


def _sender(it):
    return it.followup.send if it.response.is_done() else it.response.send_message


async def post(it, text="", view=None, *, receipt=None, fallback=True, attack=None):
    """Attach the change to a ruling or button. Plain changes can wait for finish()."""
    from apps.discord_bot.sanity_day_views import send_parts
    receipt = receipt or Receipt()
    body = receipt.with_text(text)
    if not body:
        return
    quiet = bool(receipt.req and receipt.req.quiet)
    try:
        await send_parts(_sender(it), it.followup.send, body, view, ephemeral=quiet,
                         allowed_mentions=discord.AllowedMentions.none())
    except (discord.HTTPException, PermissionError):
        if not fallback or quiet or not receipt.ids:
            raise
        # The actor can still see the ruling if the channel refused the post.
        with get_conn(receipt.req.path) as conn:
            row = conn.execute("SELECT language FROM sheet_outbox WHERE id=?", (receipt.ids[0],)).fetchone()
        notice = render("con1d_private", row[0])
        await send_parts(_sender(it), it.followup.send, notice + "\n" + body, view, ephemeral=True,
                         allowed_mentions=discord.AllowedMentions.none())
        receipt.claim(private=True)
    else:
        receipt.claim(attack=attack)


async def _deliver(path, rows, *, it=None, channel=None, late=False):
    with get_conn(path) as conn:
        rendered = list(lines(conn, rows, late=late))
    # Keep a delivery boundary at each message so a later failure doesn't replay earlier heroes.
    groups = []
    for line, ids in rendered:
        if not line:
            _mark(path, ids, "unchanged", late)
            continue
        if groups and len(groups[-1][0]) + 1 + len(line) <= 2000:
            groups[-1][0] += "\n" + line
            groups[-1][1].extend(ids)
        else:
            groups.append([line, ids])
    for body, ids in groups:
        destination = "public"
        for part in split_message(body):
            try:
                send = channel.send if channel else _sender(it)
                await send(part, allowed_mentions=discord.AllowedMentions.none())
            except Exception:
                if late:
                    raise  # never send another actor's backlog privately to this user
                destination = "private"
                text = render("con1d_private", rows[0]["language"]) + "\n" + part
                for chunk in split_message(text):
                    await _sender(it)(chunk, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        _mark(path, ids, destination, late)


async def sweep(path, *, it=None, bot=None):
    channel = getattr(it, "channel_id", None)
    if it and channel is None:
        return
    with get_conn(path) as conn:
        rows = conn.execute("SELECT * FROM sheet_outbox WHERE delivery='pending' AND channel_id IS NOT NULL "
                            + ("AND channel_id=? " if it else "") + "ORDER BY id",
                            (str(channel),) if it else ()).fetchall()
    pending = {}
    for row in rows:
        if row["interaction_id"] not in _active:
            pending.setdefault(row["interaction_id"], []).append(row)
    for key, batch in pending.items():
        if key in _active:
            continue
        # A different sweep may have delivered a later batch during an await.
        with get_conn(path) as conn:
            batch = conn.execute("SELECT * FROM sheet_outbox WHERE interaction_id=? "
                                 "AND delivery='pending' ORDER BY id", (key,)).fetchall()
        if not batch:
            continue
        _active.add(key)
        try:
            cid = int(batch[0]["channel_id"])
            target = None if it else bot.get_channel(cid) or await bot.fetch_channel(cid)
            await _deliver(path, batch, it=it, channel=target, late=True)
        except Exception:
            log.warning("Could not deliver delayed sheet changes", exc_info=True)
        finally:
            _active.discard(key)


async def run(it, callback, *args, **kwargs):
    if current.get() is not None:
        return await callback(*args, **kwargs)
    path = getattr(getattr(it, "client", None), "db_path", None)
    with request(it.user.id, getattr(it, "channel_id", None), getattr(it, "locale", None),
                 getattr(it, "id", None), path) as req:
        _active.add(req.key)
        try:
            return await callback(*args, **kwargs)
        finally:
            try:
                if req.path:
                    with get_conn(req.path) as conn:
                        rows = conn.execute("SELECT * FROM sheet_outbox WHERE interaction_id=? "
                                            "AND delivery='pending' ORDER BY id", (req.key,)).fetchall()
                    if rows:
                        await _deliver(req.path, rows, it=it)
                    await sweep(req.path, it=it)
            except Exception:
                log.exception("Sheet delivery failed. Keeping pending rows for retry")
            finally:
                _active.discard(req.key)


def _entry(callback, index):
    @wraps(callback)
    async def wrapped(*args, **kwargs):
        it = args[index] if len(args) > index else kwargs["interaction"]
        return await run(it, callback, *args, **kwargs)
    wrapped.sheet_entry = True
    if inspect.isfunction(callback):
        wrapped.__signature__ = inspect.signature(callback, eval_str=True)
    return wrapped


def command(**options):
    """GroupCog equivalent of Tree.command."""
    return lambda fn: app_commands.command(**options)(_entry(fn, 1))


class Tree(app_commands.CommandTree):
    def add_command(self, command, **kwargs):
        # GroupCog builds its children before the tree sees them. Reject a future
        # bare decorator here instead of silently missing edits from that command.
        children = command.walk_commands() if isinstance(command, app_commands.Group) else [command]
        for child in children:
            if isinstance(child, app_commands.Command) and not getattr(child.callback, "sheet_entry", False):
                raise TypeError(f"Register {child.qualified_name} with announcer.command")
        return super().add_command(command, **kwargs)

    def command(self, **options):
        register = super().command(**options)
        return lambda fn: register(_entry(fn, 0))


class View(discord.ui.View):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for item in self.children:
            self._watch(item)

    def add_item(self, item):
        self._watch(item)
        return super().add_item(item)

    def _watch(self, item):
        callback = item.callback
        if getattr(callback, "sheet_entry", False):
            return
        wrapped = _entry(callback, 0)
        wrapped.parent = self
        item.callback = wrapped


class Modal(discord.ui.Modal):
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if "on_submit" in cls.__dict__:
            cls.on_submit = _entry(cls.on_submit, 1)
