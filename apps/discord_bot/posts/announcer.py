"""Delivery belongs to the interaction that wrote the sheet, including a resumed answer."""
from __future__ import annotations

import inspect
import logging
from functools import wraps

import discord
from discord import app_commands

from apps.discord_bot.posts import replies
from apps.discord_bot.posts.channels import FORUMS, channel_scope
from engine.discord.response_watch import watch_response
from engine.storage.channel_links import current_channel, in_thread
from engine.storage.connection import get_conn
from engine.storage.requests import current, prune, request
from engine.text.i18n import render
from engine.table.console_text import mention
from engine.text.post_text import split_message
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


def _lines(conn, rows, *, it=None, late=False, asked=None):
    """Name the actor where nothing the table can see does: a late line, a press on a private panel, a command
    that already answered. A public command reply and a press on a public post say who acted by themselves."""
    source = getattr(it, "message", None)
    private_source = bool(getattr(getattr(source, "flags", None), "ephemeral", False))
    standalone = late or (it is not None and (private_source or (source is None and it.response.is_done())))
    by_id = {row["id"]: row for row in rows}
    for line, ids in lines(conn, rows, late=late, asked=asked):
        if line and standalone:
            row = by_id[ids[-1]]
            owner = conn.execute("SELECT owner_user_id FROM investigators WHERE investigator_id=?",
                                 (row["investigator_id"],)).fetchone()
            if owner and row["actor_id"] != owner[0]:
                line += " · " + render("fxcd_by", row["language"], actor=mention(row["actor_id"]))
        yield line, ids


def _visible(req, message):
    """An edit can carry a public change only in this channel and on a public message."""
    message = getattr(message, "resource", message)
    if getattr(getattr(message, "flags", None), "ephemeral", False):
        return False
    channel = getattr(getattr(message, "channel", None), "id", None)
    return channel is None or str(channel) == req.channel


class Receipt:
    """A snapshot. Acknowledge these IDs only after the post carrying them succeeded."""

    def __init__(self, it=None, *, iid=None, fields=None, asked=None, message=None):
        self.req = req = current.get()
        self.text, self.ids = "", []
        if not req or not req.path:
            return
        if message is not None and (req.quiet or not _visible(req, message)):
            return  # leave private and off-channel edits out of public delivery
        with get_conn(req.path) as conn:
            rows = conn.execute("SELECT * FROM sheet_outbox WHERE interaction_id=? AND delivery=? ORDER BY id",
                                (req.key, "quiet" if req.quiet else "pending")).fetchall()
            chosen = [r for r in rows if (iid is None or r["investigator_id"] == iid)
                      and (fields is None or r["field"] in fields)]
            rendered = _lines(conn, chosen, it=None if req.quiet else it, asked=asked)
            self.text = "\n".join(line for line, _ in rendered if line)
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

    def claim(self, *, private=False, attack=None, message=None):
        # A callback that can send or edit may only know its destination after sending.
        if self.ids and not self.req.quiet and _visible(self.req, message):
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


async def post(it, text="", view=None, *, receipt=None, fallback=True, attack=None, signed=False):
    """Attach the change to a ruling or button. Plain changes can wait for finish()."""
    # A post with its own first line (a hit applied, a heal, a ruling) says what was done. A bare change is signed,
    # and so is a post from the Keeper's private panels (signed=True), where nothing else names the Keeper.
    receipt = receipt or Receipt(it if signed or not text.strip() else None)
    body = receipt.with_text(text)
    if not body:
        return
    quiet = bool(receipt.req and receipt.req.quiet)
    try:
        await replies.send_parts(_sender(it), it.followup.send, body, view, ephemeral=quiet,
                         allowed_mentions=discord.AllowedMentions.none())
    except (discord.HTTPException, PermissionError):
        if not fallback or quiet or not receipt.ids:
            raise
        # The actor can still see the ruling if the channel refused the post.
        with get_conn(receipt.req.path) as conn:
            row = conn.execute("SELECT language FROM sheet_outbox WHERE id=?", (receipt.ids[0],)).fetchone()
        notice = render("con1d_private", row[0])
        sent = await replies.private(it, notice + "\n" + body, view, track=True,
                                     allowed_mentions=discord.AllowedMentions.none())
        if sent is not None:
            receipt.claim(private=True)
    else:
        if not quiet:
            receipt.claim(attack=attack)


async def deliver(path, rows, *, it=None, channel=None, late=False):
    with get_conn(path) as conn:
        rendered = list(_lines(conn, rows, it=it, late=late))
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
                sent = await replies.private(it, text, allowed_mentions=discord.AllowedMentions.none())
                if sent is None:
                    break  # Leave this group pending for the next sweep.
        else:
            _mark(path, ids, destination, late)


async def sweep(path, *, it=None, bot=None):
    channel = getattr(it, "channel_id", None)
    if it and channel is None:
        return
    with get_conn(path) as conn:
        if it is None:
            with conn:
                prune(conn)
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
            if getattr(target, "type", None) in FORUMS:
                # Late receipts belong only to their original destination. Leave them pending.
                log.warning("Cannot deliver a delayed sheet change to forum %s", cid)
                continue
            await deliver(path, batch, it=it, channel=target, late=True)
        except Exception:
            log.warning("Could not deliver delayed sheet changes", exc_info=True)
        finally:
            _active.discard(key)


async def run(it, callback, *args, announce=True, source_view=None, **kwargs):
    if current.get() is not None:
        return await callback(*args, **kwargs)
    watch_response(it)
    path = getattr(getattr(it, "client", None), "db_path", None)
    here = getattr(it, "channel_id", None)
    scope = await channel_scope(it)
    if scope is None:
        return await replies.private(it, render("channel_unresolved", replies.language(path, it)))
    with scope, request(it.user.id, here, getattr(it, "locale", None), getattr(it, "id", None), path) as req:
        # Inheriting a link must never make a thread's controls portable to its parent
        # or siblings. Leave ordinary channels' own retry and refusal paths intact.
        if source_view is not None and (source_view.post_in_thread or in_thread()):
            origin = source_view.post_channel_id
            if origin is not None and here is not None and str(here) != str(origin):
                return await replies.private(it, render("screen_channel", replies.language(path, it)))
        _active.add(req.key)
        try:
            return await callback(*args, **kwargs)
        except (discord.HTTPException, PermissionError) as exc:
            if not in_thread():
                raise
            # A locked thread can refuse a public response but still accept a private one.
            await replies.reply_error(it, exc, req.path)
        finally:
            try:
                if req.path and announce:
                    with get_conn(req.path) as conn:
                        rows = conn.execute("SELECT * FROM sheet_outbox WHERE interaction_id=? "
                                            "AND delivery='pending' ORDER BY id", (req.key,)).fetchall()
                    if rows:
                        await deliver(req.path, rows, it=it)
                    await sweep(req.path, it=it)
            except Exception:
                log.exception("Sheet delivery failed. Keeping pending rows for retry")
            finally:
                _active.discard(req.key)


def _entry(callback, index, *, announce=True, view=None):
    @wraps(callback)
    async def wrapped(*args, **kwargs):
        it = args[index] if len(args) > index else kwargs["interaction"]
        return await run(it, callback, *args, announce=announce, source_view=view, **kwargs)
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

    def command(self, *, announce=True, **options):
        register = super().command(**options)
        return lambda fn: register(_entry(fn, 0, announce=announce))


class View(discord.ui.View):
    def on_held(self) -> None:
        """Called after hold attaches a public message to this view."""

    def __init__(self, *args, **kwargs):
        self.post_channel_id = current_channel()
        self.post_in_thread = in_thread()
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
        wrapped = _entry(callback, 0, view=self)
        wrapped.parent = self
        item.callback = wrapped


class Modal(discord.ui.Modal):
    # False: a field is a bare input that carries its own caption (deprecated by discord.py).
    # True: the field is wrapped in discord.ui.Label. Forms that also hold selects or checkboxes
    # already need True; the rest switch together once the wrapped look is confirmed in a client.
    LABELS = False

    def add_text(self, caption: str, default: object = None, *, required: bool = False, max_length: int = 100,
                 placeholder: str | None = None, style: discord.TextStyle = discord.TextStyle.short,
                 description: str | None = None) -> discord.ui.TextInput:
        """Add a labelled field in display order and return the input that receives the answer."""
        options = dict(default=None if default is None else str(default), required=required,
                       max_length=max_length, placeholder=placeholder, style=style)
        if self.LABELS:
            item = discord.ui.TextInput(**options)
            self.add_item(discord.ui.Label(text=caption, description=description, component=item))
        else:
            item = discord.ui.TextInput(label=caption, **options)
            self.add_item(item)
        return item

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if "on_submit" in cls.__dict__:
            cls.on_submit = _entry(cls.on_submit, 1)
