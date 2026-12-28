"""Delivery belongs to the interaction that wrote the sheet, including a resumed answer."""
from __future__ import annotations

from contextlib import nullcontext
from contextvars import ContextVar
import inspect
from functools import wraps

import discord
from discord import app_commands

from engine import launch
from engine.discord import cards, controls, delivery, game_free, menu_reset, open_build, replies, tasks
from engine.discord.channels import FORUMS, channel_scope, destination
from engine.config import GAME
from engine.launch import logger
from engine.game import resolve
from engine.discord.response_watch import watch_response
from engine.storage import builds
from engine.storage.channel_links import current_channel, in_thread, linked_channel
from engine.storage.connection import get_conn
from engine.storage.requests import current, prune, request
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import split_message

log = logger(__name__)
# One bot process. A sweep must not race a handler that is still preparing its post.
_active = set()


def _mark(path, ids, delivery, late=False, attack=None, *, target=None):
    if GAME.mark_changes:
        resolve(GAME.mark_changes)(path, ids, delivery, late, attack, **({"target": target} if target else {}))


def _lines(conn, rows, *, it=None, late=False, asked=None, signed=False):
    """Name the actor where nothing the table can see does: a late line, a press on a private panel, a command
    that already answered. A public command reply and a press on a public post say who acted by themselves."""
    source = getattr(it, "message", None)
    private_source = bool(getattr(getattr(source, "flags", None), "ephemeral", False))
    standalone = signed or late or (it is not None and (private_source or (source is None and it.response.is_done())))
    if GAME.sheet_lines:
        yield from resolve(GAME.sheet_lines)(conn, rows, late=late, asked=asked, standalone=standalone)


def _visible(req, message):
    """An edit can carry a public change only in this channel and on a public message."""
    message = getattr(message, "resource", message)
    if getattr(getattr(message, "flags", None), "ephemeral", False):
        return False
    channel = getattr(getattr(message, "channel", None), "id", None)
    return channel is None or str(channel) == req.channel


class DestinationChanged(OSError):
    """The original public destination no longer belongs to the subject of this action."""


def guard_link(tx, channel, *, campaign=None, require_link=False, expected=None, parent=None):
    """Bind this request before its write. Re-read direct and inherited links on every part."""
    link = tuple(linked_channel(tx, channel, parent) or ())
    if (require_link and not link) or (link and campaign is not None and link[0] != campaign):
        raise DestinationChanged
    if expected is not None:
        # A separate campaign post may be sent from a private editor in another channel.
        if not link or link != expected:
            raise DestinationChanged
        return
    req = current.get()
    if req is None:
        return
    if req.guarded_link is None:
        req.guarded_link = link
    if req.guarded_link != link or req.channel != str(channel):
        raise DestinationChanged


class Receipt:
    """A snapshot. Acknowledge these IDs only after the post carrying them succeeded."""

    def __init__(self, it=None, *, character_id=None, fields=None, asked=None, message=None, signed=False):
        self.req = req = current.get()
        self.text, self.ids = "", []
        if not req or not req.path or not GAME.facilities.outbox:
            return
        if message is not None and (req.quiet or not _visible(req, message)):
            return  # leave private and off-channel edits out of public delivery
        with get_conn(req.path) as conn:
            rows = conn.execute("SELECT * FROM sheet_outbox WHERE interaction_id=? AND delivery=? ORDER BY id",
                                (req.key, req.sheet_delivery)).fetchall()
            chosen = [r for r in rows if (character_id is None or r["investigator_id"] == character_id)
                      and (fields is None or r["field"] in fields)]
            rendered = _lines(conn, chosen, it=None if req.quiet else it, asked=asked, signed=signed and not req.quiet)
            self.text = "\n".join(line for line, _ in rendered if line)
            self.ids = [r["id"] for r in chosen]

    def with_text(self, text):
        return "\n".join(filter(None, (self.text, text.strip())))

    async def followup(self, it, **options):
        """A new public roll post after the answer, with its message for later edits."""
        if self.text and not self.req.quiet:
            return await _announce(it, self.req.channel, wait=True, **options)
        return await it.followup.send(wait=True, **options)

    def attach(self, embed):
        if self.text and not cards.with_receipt(embed, self.text):
            self.ids = []  # leave a full embed intact and deliver separately

    def claim(self, *, private=False, attack=None, message=None):
        # A callback that can send or edit may only know its destination after sending.
        if self.ids and not self.req.quiet and _visible(self.req, message):
            _mark(self.req.path, self.ids, "private" if private else "claimed", attack=attack)


def private_only():
    """A read-only acknowledgement must not flush this or an earlier interaction's sheet changes."""
    req = current.get()
    if req:
        req.private_only = True


def _announcement_channel(it, channel_id):
    if channel_id is not None and str(getattr(it, "channel_id", None)) != channel_id:
        raise DestinationChanged
    channel = getattr(it, "channel", None)
    if (getattr(channel, "type", None) in FORUMS
            or channel is not None and str(getattr(channel, "id", None)) != channel_id):
        raise DestinationChanged
    if not callable(getattr(channel, "send", None)):
        lookup = getattr(getattr(it, "client", None), "get_channel", None)
        if lookup and channel_id:
            channel = lookup(int(channel_id))
    if channel is None and not hasattr(it, "channel"):
        # Interaction-only adapters have no channel interface. A Discord
        # interaction with a missing or unusable channel takes the failure path.
        return None
    if (str(getattr(channel, "id", None)) != channel_id or getattr(channel, "type", None) in FORUMS
            or not callable(getattr(channel, "send", None))):
        raise DestinationChanged
    return channel


def campaign_sender(it, send, check):
    """One local post. Switch the whole post to followups only on a definite first-part refusal."""
    first = True
    followup = False

    async def part(*args, **options):
        nonlocal first, followup
        if not followup:
            try:
                result = await send(*args, **options)
            except discord.Forbidden:
                if not first or not it.response.is_done():
                    raise
                followup = True
            else:
                first = False
                return result
        # The failed send or a previous part may have outlived the link.
        check()
        return await it.followup.send(*args, wait=True, **options)

    return part


async def announce(it, channel_id, *args, check, fallback_on_forbidden=False, **options):
    """A public result of a control, including one with no sheet receipt."""
    check()
    if not it.response.is_done() and hasattr(it, "channel"):
        await it.response.defer()
        check()
    return await _announce(it, channel_id, *args, check=check, standalone=True,
                           fallback_on_forbidden=fallback_on_forbidden, **options)


async def _announce(it, channel_id, *args, check=None, standalone=False, fallback_on_forbidden=False, **options):
    """Prefer a standalone post. Only an explicit HTTP refusal is safe to send again."""
    if not it.response.is_done():
        if channel_id is not None and str(getattr(it, "channel_id", None)) != channel_id:
            raise DestinationChanged
        return await it.response.send_message(*args, **options)
    channel = _announcement_channel(it, channel_id)
    if channel is None:
        return await replies.sender(it)(*args, **options)
    payload = {k: v for k, v in options.items() if k not in ("ephemeral", "wait")}
    try:
        sent = await channel.send(*args, **payload)
    except discord.HTTPException as error:
        # The failed await can outlive the link or the presser's authority.
        if standalone and not (fallback_on_forbidden and error.status == 403):
            raise
        req = current.get()
        if delivery.record(it).reserved or (req and (req.quiet or req.private_only)):
            raise
        if _announcement_channel(it, channel_id) is None:
            raise DestinationChanged
        if check:
            check()
        elif req and req.guarded_link is not None:
            with get_conn(req.path) as conn:
                guard_link(conn, it.channel_id)
        # The watched webhook counts its own success.
        options.setdefault("wait", True)
        return await it.followup.send(*args, **options)
    delivery.shown(it)
    return sent


async def post(it, text="", view=None, *, receipt=None, fallback=True, attack=None, signed=False,
               fallback_view=False, check=None, parts=None, standalone=False):
    """Attach the change to a ruling or button. Plain changes can wait for finish()."""
    req = current.get()
    send = _post(it, text, view, receipt, fallback, attack, signed, fallback_view, check, parts, standalone)
    return await replies.committed(it, send, number=req.roll_id if req else None, path=req.path if req else None)


async def _post(it, text, view, receipt, fallback, attack, signed, fallback_view, check, parts, standalone):
    # A post with its own first line (a hit applied, a heal, a ruling) says what was done. A bare change is signed,
    # and so is a post from the Keeper's private panels (signed=True), where nothing else names the Keeper.
    receipt = receipt or Receipt(it if signed or not text.strip() else None)
    body = receipt.with_text(text)
    if not body:
        return delivery.Status.DELIVERED
    quiet = bool(receipt.req and receipt.req.quiet)
    before = delivery.record(it).sent

    async def send(*args, **kwargs):
        if not quiet:
            if check:
                check()
            elif receipt.req and receipt.req.guarded_link is not None:
                raise DestinationChanged
            if standalone:
                channel = receipt.req.channel if receipt.req else str(it.channel_id)
                return await announce(it, channel, *args, check=check, **kwargs)
            if receipt.text:
                return await _announce(it, receipt.req.channel, *args, check=check, **kwargs)
        return await replies.sender(it)(*args, **kwargs)

    try:
        sent = await replies.send_parts(send, send, body, view, ephemeral=quiet, parts=parts,
                         allowed_mentions=discord.AllowedMentions.none())
        if sent is None:
            raise OSError("No post delivered")
    except (discord.HTTPException, OSError) as error:
        if check:
            # Even a failed private fallback must never put this onto a different public table.
            receipt.claim(private=True)
        if callable(fallback) and not quiet:
            return await fallback(body, view, error)
        if check and view:
            try:
                check()
            except DestinationChanged:
                view = None
        if not fallback_view and delivery.record(it).sent != before:
            raise
        if fallback and not quiet and (not GAME.facilities.outbox or not receipt.ids):
            lang = replies.language(receipt.req.path if receipt.req else None, it)
            if await replies.private(it, render("post_private", lang) + "\n" + body,
                                     view if fallback_view else None,
                                     allowed_mentions=discord.AllowedMentions.none()) is None:
                raise
            return delivery.Status.SAVED
        if not fallback or quiet or not receipt.ids:
            raise
        # The actor can still see the ruling if the channel refused the post.
        with get_conn(receipt.req.path) as conn:
            row = conn.execute("SELECT language FROM sheet_outbox WHERE id=?", (receipt.ids[0],)).fetchone()
        notice = render("change_private", row[0])
        sent = await replies.private(it, notice + "\n" + body, view if fallback_view else None,
                                     allowed_mentions=discord.AllowedMentions.none())
        if sent is None:
            raise
        receipt.claim(private=True)
        return delivery.Status.SAVED
    else:
        if not quiet:
            receipt.claim(attack=attack)
        return delivery.Status.DELIVERED


async def campaign_target(it, path, targets):
    """Resolve one captured destination. The caller checks the link again at each send."""
    channel = await destination(it, [target for target, _ in targets])
    target = str(channel.id if channel else it.channel_id)
    expected = dict(targets).get(target)
    if not expected:
        raise DestinationChanged
    with get_conn(path) as conn:
        guard_link(conn, target, expected=expected)
    return channel or _announcement_channel(it, target), target, expected


async def deliver(path, rows=None, *, it=None, channel=None, late=False):
    """With no batch supplied, publish this guarded press's own standalone changes only."""
    guarded = rows is None
    targets = None
    with get_conn(path) as conn:
        if guarded:
            req = current.get()
            if (not req or not req.path or req.quiet or (req.guarded_link is None and req.targets is None) or late
                    or str(req.path) != str(path) or req.key != str(getattr(it, "id", None))
                    or channel is not None or not it or not GAME.facilities.outbox):
                return
            targets = req.targets
            rows = conn.execute("SELECT * FROM sheet_outbox WHERE interaction_id=? "
                                "AND delivery='private' ORDER BY id", (req.key,)).fetchall()
        if not rows:
            return
        if it is not None and targets is None:
            rec = delivery.record(it)
            if rec.reserved or (late and rec.original and not rec.shown):
                # The first followup could fill a private reservation, even for the
                # writer's own pending change. Keep the interaction for its answer.
                channel = getattr(it, "channel", None)
                if (str(getattr(channel, "id", None)) != rows[0]["channel_id"]
                        or not callable(getattr(channel, "send", None))):
                    return
        if getattr(channel, "type", None) in FORUMS:
            log.warning("Cannot deliver a sheet change to forum %s", rows[0]["channel_id"])
            return
        rendered = list(_lines(conn, rows, it=it, late=late))
    # Keep a delivery boundary at each message so a later failure doesn't replay earlier heroes.
    groups = []
    for line, ids in rendered:
        if not line:
            _mark(path, ids, "unchanged", late)
            continue
        if groups and len(groups[-1][0]) + 1 + len(line) <= limits.MESSAGE:
            groups[-1][0] += "\n" + line
            groups[-1][1].extend(ids)
        else:
            groups.append([line, ids])
    if targets is not None:
        fallback = render("change_private", rows[0]["language"])
        if req.read_at:
            fallback += " " + req.read_at
        try:
            channel, target, expected = await campaign_target(it, path, targets)
        except (LookupError, OSError, discord.DiscordException, AttributeError):
            for part in split_message(fallback + "\n" + "\n".join(body for body, _ in groups)):
                await replies.private(it, part, allowed_mentions=discord.AllowedMentions.none())
            return
    for body, ids in groups:
        destination = "public"
        for part in split_message(body):
            try:
                if guarded:
                    with get_conn(path) as conn:
                        if targets is None:
                            guard_link(conn, it.channel_id)
                        else:
                            guard_link(conn, target, expected=expected)
                mentions = discord.AllowedMentions.none()
                if channel is not None:
                    await channel.send(part, allowed_mentions=mentions)
                else:
                    await _announce(it, rows[0]["channel_id"], part, allowed_mentions=mentions)
            except Exception as exc:
                tasks.propagate(exc)
                if late or (channel is not None and targets is None):
                    raise  # Leave it pending. A private reply is not its destination.
                destination = "private"
                notice = fallback if targets is not None else render("change_private", rows[0]["language"])
                text = notice + "\n" + part
                sent = await replies.private(it, text, allowed_mentions=discord.AllowedMentions.none())
                if sent is None:
                    break  # Leave this group pending for the next sweep.
        else:
            _mark(path, ids, destination, late, target=target if targets is not None else None)


async def sweep(path, *, it=None, bot=None):
    if not GAME.facilities.outbox:
        return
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
            target = None
            if it is None:
                target = bot.get_channel(cid) or await bot.fetch_channel(cid)
            await deliver(path, batch, it=it, channel=target, late=True)
        except Exception as exc:
            tasks.propagate(exc)
            log.warning("Could not deliver delayed sheet changes", exc_info=True)
        finally:
            _active.discard(key)


async def run(it, callback, *args, announce=True, source_view=None, control=False, defer_private=False, **kwargs):
    """Run one command, button, menu or form with its sheet delivery. For a control or form (`control`), what the
    press showed is recorded (engine/discord/delivery.py); when it is over and showed nothing, replies.settle
    logs it and sends the one private note. Only commands reserving a private answer need that check."""
    if current.get() is not None:
        return await callback(*args, **kwargs)
    if launch._universal:
        game = launch.peek()
        routed = it.extras.get("routed_game")
        if (game is None or game.key != routed or it.client.started.get(routed) is not game
                or it.client.db_path != it.client.database_paths.get(routed)):
            log.error("Refused interaction %s: routed game %s, context game %s",
                      it.id, routed, game.key if game else None)
            return await game_free.reply(it)
    watch_response(it)
    rec = delivery.watch(it, control=control)
    # Channel resolution can itself need Discord. A list press or a submitted editor form
    # can acknowledge now, unlike a button whose first answer may have to open a form.
    if getattr(source_view, "build_card", None) and isinstance(source_view, discord.ui.Modal):
        # Bound forms skip interaction_check. Freeze their inputs before even the acknowledgement can wait.
        if capture := getattr(source_view, "capture_submission", None):
            capture(it)
        if not it.response.is_done():
            await it.response.defer()
    elif defer_private:
        await replies.defer_private(it)
    elif control and not it.response.is_done():
        custom = (getattr(it, "data", None) or {}).get("custom_id")
        update = getattr(source_view, "defer_update", False) or getattr(callback, "defer_update", False)
        if (update and replies.on_private_screen(it)
                or isinstance(custom, str) and controls.bare(custom).startswith(("screen:jlist:", "screen:jform:"))):
            await it.response.defer()
    path = getattr(getattr(it, "client", None), "db_path", None)
    here = getattr(it, "channel_id", None)
    scope = await channel_scope(it)
    if scope is None:
        return await replies.private(it, render("channel_unresolved", replies.language(path, it)))
    ending = builds.collecting() if GAME.commands.open_draft else nullcontext([])
    with scope, request(it.user.id, here, getattr(it, "locale", None), getattr(it, "id", None), path) as req, \
            ending as ended:
        # Inheriting a link must never make a thread's controls portable to its parent
        # or siblings. Leave ordinary channels' own retry and refusal paths intact.
        if isinstance(source_view, View) and (source_view.post_in_thread or in_thread()):
            origin = source_view.post_channel_id
            if origin is not None and here is not None and str(here) != str(origin):
                return await replies.private(it, render("screen_channel", replies.language(path, it)))
        if req.key in _active:
            # Only the first delivery owns the write, pending receipts and cleanup.
            return await replies.private(it, render("action_gone", replies.language(path, it)))
        _active.add(req.key)
        settle = False
        try:
            if getattr(source_view, "build_card", None):
                result = await open_build.dispatch(it, source_view, callback, args, kwargs)
            elif guard := getattr(source_view, "private_control", None):
                result = await guard(it, callback, args, kwargs)
            else:
                result = await callback(*args, **kwargs)
            settle = True
            return result
        except (discord.HTTPException, PermissionError) as exc:
            if not in_thread():
                # A command error handler still needs to fill its own private reservation.
                settle = isinstance(exc, discord.HTTPException) and not rec.reserved
                raise
            # A locked thread can refuse a public response but still accept a private one.
            await replies.reply_error(it, exc, req.path)
        finally:
            try:
                # Ending a shared screen and routing a receipt can both contact
                # a different channel, even when the callback sent no text.
                if control and (ended or req.targets is not None) and not it.response.is_done():
                    await it.response.defer()
                if ended:
                    await open_build.ended(it, ended)
            except Exception as exc:
                if tasks.critical(it, exc):
                    _active.discard(req.key)
                    raise
                log.exception("Could not end the shared card after interaction %s", getattr(it, "id", None))
            outbox = not req.private_only and bool(req.path and announce and GAME.facilities.outbox)
            try:
                if outbox and req.targets is not None:
                    await deliver(req.path, it=it)
                if outbox:
                    with get_conn(req.path) as conn:
                        rows = conn.execute("SELECT * FROM sheet_outbox WHERE interaction_id=? "
                                            "AND delivery='pending' ORDER BY id", (req.key,)).fetchall()
                    if rows:
                        await deliver(req.path, rows, it=it)
            except Exception as exc:
                if tasks.critical(it, exc):
                    _active.discard(req.key)
                    raise
                log.exception("Sheet delivery failed. Keeping pending rows for retry")
            try:
                if settle and (control or rec.reserved):
                    # This press's own sheet delivery counts; other requests' late lines (sweep) do not.
                    await replies.settle(it, callback, req.path)
                if control and rec.form:
                    try:
                        await menu_reset.redraw(it, source_view)
                    except Exception as exc:
                        tasks.propagate(exc)
                        log.exception("Menu edit failed after interaction %s", it.id)
                if outbox:
                    await sweep(req.path, it=it)
            except Exception as exc:
                tasks.propagate(exc)
                log.exception("Delivery after interaction %s failed", getattr(it, "id", None))
            finally:
                _active.discard(req.key)


def _entry(callback, index, *, announce=True, view=None, control=False, defer_private=False):
    @wraps(callback)
    async def wrapped(*args, **kwargs):
        it = args[index] if len(args) > index else kwargs["interaction"]
        source = args[0] if control and index == 1 else view
        return await run(it, callback, *args, announce=announce, source_view=source, control=control,
                         defer_private=defer_private, **kwargs)
    wrapped.sheet_entry = True
    if inspect.isfunction(callback):
        wrapped.__signature__ = inspect.signature(callback, eval_str=True)
    return wrapped


def command(*, defer_private=False, **options):
    """GroupCog equivalent of Tree.command."""
    return lambda fn: app_commands.command(**options)(_entry(fn, 1, defer_private=defer_private))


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


def _db_path(it):
    return getattr(getattr(it, "client", None), "db_path", None)


_checking = ContextVar("checking", default=False)


def _answers_refusal(check):
    """An interaction_check that refuses without answering gets the shared "not yours" answer, once, from the
    outermost check: an override may still allow a press its super() refused, and JoinedView asks its parts."""
    @wraps(check)
    async def checked(self, interaction):
        if getattr(self, "build_card", None):
            # Admission moves to dispatch where plain forms are covered too.
            return True
        outer = not _checking.get()
        token = _checking.set(True)
        try:
            allowed = await check(self, interaction)
        finally:
            _checking.reset(token)
        if outer and not allowed and not interaction.response.is_done():
            await replies.refuse(interaction, "not_yours")
        return allowed
    checked.answers_refusal = True
    return checked


def _wrap_check(cls, base):
    """Wrap the check a subclass defines or inherits from a mix-in; never the library's own default."""
    own = inspect.getattr_static(cls, "interaction_check")   # also one inherited from a mix-in
    if isinstance(own, (classmethod, staticmethod)):
        raise TypeError(f"{cls.__qualname__}.interaction_check must be an async instance method")
    check = cls.interaction_check
    if check is not base.interaction_check and not getattr(check, "answers_refusal", False):
        cls.interaction_check = _answers_refusal(check)


class View(discord.ui.View):
    # Opt in only when every private control can update in place. A form
    # needs the initial response and cannot follow a deferred update.
    defer_update = False

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        _wrap_check(cls, discord.ui.View)

    async def on_error(self, interaction, error, item):
        """Every error gets a private answer. Views with their own handling override this."""
        await replies.reply_error(interaction, error, _db_path(interaction))

    def to_components(self):
        controls.prepare(self)
        return super().to_components()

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

    def _watch(self, item, *, bind=False):
        callback = item.callback
        if getattr(callback, "sheet_entry", False):
            if not bind or getattr(callback, "parent", None) is self:
                return
            # A copied control must dispatch against the card that now displays it.
            callback = callback.__wrapped__
        wrapped = _entry(callback, 0, view=self, control=True)
        wrapped.parent = self
        item.callback = wrapped


class Modal(discord.ui.Modal):
    async def _scheduled_task(self, interaction, *args, **kwargs):
        # discord.py refreshes the same TextInputs before interaction_check. Never let
        # a second delivery replace a shared form's fields during its acknowledgement.
        if not (getattr(self, "build_card", None) or getattr(self, "sharing", False)):
            return await super()._scheduled_task(interaction, *args, **kwargs)
        if getattr(self, "_submitting", False):
            return await open_build.expired(interaction)
        self._submitting = True
        try:
            return await super()._scheduled_task(interaction, *args, **kwargs)
        finally:
            self._submitting = False

    def to_dict(self):
        controls.prepare(self, form=True)
        return super().to_dict()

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
        submit = cls.on_submit   # defined here or inherited from a mix-in; a wrapped base's is left alone
        if submit is not discord.ui.Modal.on_submit and not getattr(submit, "sheet_entry", False):
            cls.on_submit = _entry(submit, 1, control=True)
        _wrap_check(cls, discord.ui.Modal)

    async def on_error(self, interaction, error):
        """Every error gets a private answer. Forms with their own handling override this."""
        await replies.reply_error(interaction, error, _db_path(interaction))
