"""Delivery belongs to the interaction that wrote the sheet, including a resumed answer."""
from __future__ import annotations

from contextlib import nullcontext
from contextvars import ContextVar
import inspect
from functools import wraps

import discord
from discord import app_commands

from engine import launch
from engine.discord import (
    controls, delivery, form_drafts, game_free, menu_reset, notifications, open_build, replies, sheet_receipts, tasks,
)
from engine.discord.channels import FORUMS, channel_scope, destination
from engine.config import GAME
from engine.game import resolve
from engine.launch import logger
from engine.discord.response_watch import measured, watch_response
from engine.storage import builds
from engine.storage.channel_links import current_channel, in_thread
from engine.storage.connection import busy, get_conn
from engine.storage.requests import current, prune, request
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import split_message
from engine.discord.sheet_receipts import (
    _mark, _lines, DestinationChanged, Receipt, _announce, campaign_target,
)

log = logger(__name__)
# One bot process. A sweep must not race a handler that is still preparing its post.
_active = set()


async def announce(it, channel_id, *args, check, fallback_on_forbidden=False, notify=(), **options):
    """A public result of a control, including one with no sheet receipt."""
    check()
    if (not it.response.is_done() and hasattr(it, "channel")
            and getattr(it, "type", None) != discord.InteractionType.application_command):
        await it.response.defer()
        check()
    return await _announce(it, channel_id, *args, check=check, standalone=True, notify=notify,
                           fallback_on_forbidden=fallback_on_forbidden, **options)


async def post(it, text="", view=None, *, receipt=None, fallback=True, attack=None, signed=False,
               fallback_view=False, check=None, parts=None, standalone=False, notify=(), gm_subject=None):
    """Attach the change to a ruling or button. Plain changes can wait for finish()."""
    req = current.get()
    send = _post(it, text, view, receipt, fallback, attack, signed, fallback_view, check, parts, standalone, notify,
                 gm_subject)
    return await replies.committed(it, send, number=req.roll_id if req else None, path=req.path if req else None)


async def _post(it, text, view, receipt, fallback, attack, signed, fallback_view, check, parts, standalone, notify,
                gm_subject=None):
    # A post with its own first line (a hit applied, a heal, a ruling) says what was done. A bare change is signed,
    # and so is a post from the Keeper's private panels (signed=True), where nothing else names the Keeper.
    receipt = receipt or Receipt(it if signed or not text.strip() else None)
    body = receipt.with_text(text)
    if not body:
        return delivery.Status.DELIVERED
    notify = (*notify, *receipt.notify)
    quiet = bool(receipt.req and receipt.req.quiet)
    if view and not quiet and GAME.commands.fresh_recipients:
        notify = (*notify, *resolve(GAME.commands.fresh_recipients)(view))
    before = delivery.record(it).sent
    caller_guarded = check is not None
    if notify and not quiet and not caller_guarded and not (receipt.req and receipt.req.guarded_link is not None):
        check = notifications.link_guard(it)

    async def send(*args, **kwargs):
        if not quiet:
            if not check and receipt.req and receipt.req.guarded_link is not None:
                raise DestinationChanged
            if standalone:
                channel = receipt.req.channel if receipt.req else str(it.channel_id)
                return await announce(it, channel, *args, check=check, **kwargs)
            if receipt.text:
                return await _announce(it, receipt.req.channel, *args, check=check, **kwargs)
        return await replies.sender(it)(*args, **kwargs)

    try:
        sent = await replies.send_parts(send, send, body, view, ephemeral=quiet, parts=parts,
                                        gm_subject=gm_subject,
                                        notify=() if quiet else notify, ping_it=it, check=None if quiet else check,
                                        allowed_mentions=discord.AllowedMentions.none())
        if sent is None:
            raise OSError("No post delivered")
    except (discord.HTTPException, OSError) as error:
        if caller_guarded or isinstance(error, DestinationChanged):
            # A sweep cannot replay the caller's guard or safely post after a relink.
            # Ordinary transport failures on the automatic guard remain retryable.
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
            notice = render("post_private", lang) if isinstance(error, DestinationChanged) else replies.uncertain_post(lang)
            if await replies.private(it, notifications.failure(it, lang, notice) + "\n" + body,
                                     view if fallback_view else None,
                                     allowed_mentions=discord.AllowedMentions.none()) is None:
                raise
            return delivery.Status.SAVED
        if not fallback or quiet or not receipt.ids:
            raise
        # The actor can still see the ruling if the channel refused the post.
        with get_conn(receipt.req.path) as conn:
            row = conn.execute("SELECT language FROM sheet_outbox WHERE id=?", (receipt.ids[0],)).fetchone()
        notice = notifications.failure(it, row[0], render("change_private", row[0]))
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


async def deliver(path, rows=None, *, it=None, channel=None, late=False, notify=()):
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
    live = current.get() if it is not None and not late else None
    if live and live.key == str(it.id):
        # An earlier card may have exhausted both routes. Its bare receipt is a copy.
        owners = sheet_receipts.changed(live, (i for _, ids in groups for i in ids))
        notify = (*notify, *(uid for uid in owners if uid not in delivery.record(it).pings))
    if notify and it is not None and not late:
        notifications.pending(it, notify)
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
    guard = notifications.link_guard(it, channel, path=path) if notify and not late and it is not None else None

    def check():
        if guarded:
            with get_conn(path) as conn:
                if targets is None:
                    sheet_receipts.guard_link(conn, it.channel_id)
                else:
                    sheet_receipts.guard_link(conn, target, expected=expected)
        if guard:
            guard()

    async def send(part, **options):
        if channel is not None:
            return await channel.send(part, **options)
        return await _announce(it, rows[0]["channel_id"], part, check=check, **options)

    # Membership and the allowance span all the separately acknowledged receipt groups.
    recipients = await notifications.prepare(it, notify, channel) if notify and not late and it is not None else None
    named = set()
    for index, (body, ids) in enumerate(groups):
        if late:
            await launch.between_items()
        if live and notify:
            owners = sheet_receipts.changed(live, ids)
            body = notifications.tags(body, (u for u in owners if u not in named))
            named.update(owners)
        try:
            await replies.send_parts(send, send, body, None, check=check, prepared=recipients,
                                     allowed_mentions=discord.AllowedMentions.none())
        except Exception as exc:
            tasks.propagate(exc)
            if late:
                raise
            if isinstance(exc, DestinationChanged):
                # Never leave the old table's pending lines for a sweep in the new one.
                remaining = groups[index:]
                _mark(path, [i for _, group in remaining for i in group], "private")
                notice = fallback if targets is not None else render("change_private", rows[0]["language"])
                text = notifications.failure(it, rows[0]["language"], notice)
                await replies.private(it, "\n".join([text, *(line for line, _ in remaining)]),
                                      allowed_mentions=discord.AllowedMentions.none())
                return
            if channel is not None and targets is None:
                raise
            notice = fallback if targets is not None else render("change_private", rows[0]["language"])
            if await replies.private(it, notice + "\n" + body, allowed_mentions=discord.AllowedMentions.none()) is None:
                continue
            _mark(path, ids, "private")
        else:
            _mark(path, ids, "public", late, target=target if targets is not None else None)


@measured("sweep")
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
        await launch.between_items()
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


def _entry_name(it, *args, **kwargs):
    if it.type is discord.InteractionType.modal_submit:
        return "form"
    if it.type is discord.InteractionType.component:
        return "control"
    return it.extras.get("entry", "command")


def wrong_recipient(view, it):
    recipient = getattr(view, "private_recipient", None)
    return recipient is not None and not getattr(view, "build_card", None) and str(it.user.id) != str(recipient)


@measured(_entry_name)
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
    # A private screen's recipient also owns its forms. Check before draft capture,
    # deferral or claiming the panel. Shared cards authorize through open_build.
    if wrong_recipient(source_view, it):
        return await replies.refuse(it, "not_yours", hidden=True, foreign=True)
    delivery.bind_continuation(it, source_view)
    if (retry := getattr(source_view, "draft", None)) and isinstance(retry, form_drafts.Draft) and retry.user == it.user.id:
        rec.draft = retry
    if getattr(source_view, "keep_draft", False) and rec.draft is None:
        source_view.capture_submission(it)
    # Channel resolution can itself need Discord. A list press or a submitted editor form
    # can acknowledge now, unlike a button whose first answer may have to open a form.
    if getattr(source_view, "build_card", None) and isinstance(source_view, discord.ui.Modal):
        # Bound forms skip interaction_check. Freeze their inputs before even the acknowledgement can wait.
        if rec.draft is None and (capture := getattr(source_view, "capture_submission", None)):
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
        return await form_drafts.unavailable(it, render("channel_unresolved", replies.language(path, it)))
    ending = builds.collecting() if GAME.commands.open_draft else nullcontext([])
    with scope, request(it.user.id, here, getattr(it, "locale", None), getattr(it, "id", None), path) as req, \
            ending as ended:
        req.guild = getattr(it, "guild_id", None)
        # Inheriting a link must never make a thread's controls portable to its parent
        # or siblings. Leave ordinary channels' own retry and refusal paths intact.
        if isinstance(source_view, View) and (source_view.post_in_thread or in_thread()):
            origin = source_view.post_channel_id
            if origin is not None and here is not None and str(here) != str(origin):
                return await form_drafts.unavailable(it, render("screen_channel", replies.language(path, it)))
        if req.key in _active:
            # Only the first delivery owns the write, pending receipts and cleanup.
            if rec.draft:
                return await rec.draft.busy(it)
            return await form_drafts.unavailable(it, render("action_gone", replies.language(path, it)))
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
            if rec.continuation:
                rec.continuation.failed = True
            if not in_thread():
                # A command error handler still needs to fill its own private reservation.
                settle = isinstance(exc, discord.HTTPException) and not rec.reserved
                raise
            # A locked thread can refuse a public response but still accept a private one.
            await replies.reply_error(it, exc, req.path)
        except Exception as exc:
            if rec.continuation:
                rec.continuation.failed = True
            if busy(exc) or isinstance(exc, launch.WorkerBusy):
                # Reply while the request still knows whether a write committed.
                req.private_only = True
                return await replies.reply_error(it, exc, req.path)
            raise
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
                if busy(exc):
                    outbox = False
                    if not delivery.seen(it):
                        await replies.database_busy(it)
                else:
                    log.exception("Sheet delivery failed. Keeping pending rows for retry")
            try:
                if rec.continuation:
                    await delivery.finish_continuation(it, req)
                if rec.pings and (warning := notifications.warning(it, replies.language(req.path, it))):
                    await replies.private(it, warning, allowed_mentions=discord.AllowedMentions.none())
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
                if not busy(exc):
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
        if isinstance(retry := getattr(self, "draft", None), form_drafts.Draft) and retry.user == interaction.user.id:
            delivery.record(interaction).draft = retry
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
        if wrong_recipient(self, interaction):
            return await replies.refuse(interaction, "not_yours", hidden=True, foreign=True)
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
        form_drafts.mark_labels(self)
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
