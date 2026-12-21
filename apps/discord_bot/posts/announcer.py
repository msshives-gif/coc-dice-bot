"""Delivery belongs to the interaction that wrote the sheet, including a resumed answer."""
from __future__ import annotations

import asyncio
import inspect
import logging
from functools import wraps
from time import monotonic
from typing import Optional

import discord
from discord import app_commands

from apps.discord_bot.posts import replies
from cocbot.db.connection import get_conn
from cocbot.db.sheet_outbox import current, prune, request
from cocbot.i18n import render
from cocbot.ui.keeper_text import mention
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


def post_channel(db_path: str, campaign_id: int, here: Optional[object]) -> Optional[str]:
    """Where a campaign's public line goes. No channel is stored as the main one: the channel the action happened in
    when it is one of the campaign's, else the first linked; None when it has none."""
    with get_conn(db_path) as conn:
        linked = [r[0] for r in conn.execute("SELECT channel_id FROM campaign_channels WHERE campaign_id=? "
                                             "ORDER BY utc_epoch(added_at) NULLS LAST, rowid", (int(campaign_id),))]
    if not linked:
        return None
    return str(here) if here is not None and str(here) in linked else linked[0]


def keeper_mention(conn, campaign_id: int) -> str:
    """The primary Keeper's mention ('' when the campaign has none)."""
    r = conn.execute("SELECT user_id FROM campaign_members WHERE campaign_id=? AND role='keeper' AND status='active'",
                     (int(campaign_id),)).fetchone()
    return mention(r[0]) if r else ""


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
            await deliver(path, batch, it=it, channel=target, late=True)
        except Exception:
            log.warning("Could not deliver delayed sheet changes", exc_info=True)
        finally:
            _active.discard(key)


def _warn(*args):
    try:
        log.warning(*args)
    except Exception:
        pass


def _control(it):
    data = getattr(it, "data", None) or {}
    if "custom_id" in data:
        # Screen detail can include typed names. Untagged IDs are opaque, even on old posts.
        kind, sep, rest = data["custom_id"].partition(":")
        if kind == "screen" and ":" in rest:
            return "screen:" + rest.partition(":")[0]
        return kind if sep else "component"
    return getattr(getattr(it, "command", None), "qualified_name", None) or data.get("name") or "?"


# Arrival alone can be clock skew. Report the first immediately, then one sample and
# count per minute, even if the burst stops before another interaction arrives.
_late_count = 0
_next_late = 0.0


def _report_late(sample):
    global _late_count, _next_late
    try:
        _next_late = monotonic() + 60
        asyncio.get_running_loop().run_in_executor(
            None, _warn, "Interaction %s %r arrived %.3fs late, answer took %.3fs (late count %d)",
            *sample, _late_count)
    except Exception:
        pass
    _late_count = 0


class _TimedResponse:
    """Time the initial Discord answer, including a defer, independently of later edits and delivery."""

    def __init__(self, it):
        self.start = monotonic()
        self.late = max(0.0, (discord.utils.utcnow() - it.created_at).total_seconds())
        self.it = it
        self.response = it.response
        self.deadline = asyncio.get_running_loop().call_later(90, self.finish, False)

    def __getattr__(self, name):
        method = getattr(self.response, name)
        if name not in ("send_message", "edit_message", "send_modal", "defer", "autocomplete", "pong"):
            return method

        async def answer(*args, **kwargs):
            result = await method(*args, **kwargs)
            self.finish()
            return result
        return answer

    def finish(self, answered=True):
        global _late_count
        try:
            if self.deadline is None:
                return
            self.deadline.cancel()
            self.deadline = None
            now = monotonic()
            elapsed = now - self.start
            if answered and self.late <= 2 and elapsed <= 2:
                return
            loop = asyncio.get_running_loop()
            sample = (self.it.id, _control(self.it), self.late, elapsed)
            if not answered or elapsed > 2:
                outcome = "answer took" if answered else "unanswered after"
                loop.run_in_executor(None, _warn, "Interaction %s %r arrival delay %.3fs, " + outcome + " %.3fs",
                                     *sample)
            else:
                _late_count += 1
                if _late_count == 1:
                    if now >= _next_late:
                        _report_late(sample)
                    else:
                        loop.call_later(_next_late - now, _report_late, sample)
        except Exception:
            pass  # Diagnostics must never change the answer or mask its exception.


def watch_response(it):
    """Dispatch precedes checks, live callbacks and dead-button recovery. discord.py 2.7 caches
    the response in _cs_response. Keep the original object responsible for every operation."""
    try:
        if isinstance(it.response, _TimedResponse):
            return it.response
        timer = _TimedResponse(it)
        if isinstance(it, discord.Interaction):
            it._cs_response = timer
        else:
            it.response = timer
        return timer
    except Exception:
        return None


async def run(it, callback, *args, announce=True, **kwargs):
    if current.get() is not None:
        return await callback(*args, **kwargs)
    watch_response(it)
    path = getattr(getattr(it, "client", None), "db_path", None)
    with request(it.user.id, getattr(it, "channel_id", None), getattr(it, "locale", None),
                 getattr(it, "id", None), path) as req:
        _active.add(req.key)
        try:
            return await callback(*args, **kwargs)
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


def _entry(callback, index, *, announce=True):
    @wraps(callback)
    async def wrapped(*args, **kwargs):
        it = args[index] if len(args) > index else kwargs["interaction"]
        return await run(it, callback, *args, announce=announce, **kwargs)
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
