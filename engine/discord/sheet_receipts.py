"""Public announcements and sheet receipts check their channel before delivery."""
from __future__ import annotations

from functools import partial

import discord

from engine.discord import cards, delivery, notifications, replies
from engine.discord.channels import FORUMS, resolve_destination
from engine.config import GAME
from engine.table import pings
from engine.game import resolve
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.storage.requests import current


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


DestinationChanged = notifications.DestinationChanged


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


def changed(req, ids):
    """Only the live writer knows the owners. Net-zero changes have no rendered line."""
    if req and not req.quiet:
        return pings.recipients(req.actor, waiting=(u for i in ids for u in req.sheet_pings.get(i, ())))
    return ()


class Receipt:
    """A snapshot. Acknowledge these IDs only after the post carrying them succeeded."""

    def __init__(self, it=None, *, character_id=None, fields=None, asked=None, message=None, signed=False):
        self.req = req = current.get()
        self.text, self.ids, self.notify = "", [], ()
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
            visible = [(line, ids) for line, ids in rendered if line]
            self.text = "\n".join(line for line, _ in visible)
            if not message:
                self.notify = changed(req, (i for _, ids in visible for i in ids))
            self.ids = [r["id"] for r in chosen]

    def with_text(self, text):
        return "\n".join(filter(None, (self.text, text.strip())))

    async def followup(self, it, *, notify=(), **options):
        """A new public roll post after the answer, with its message for later edits."""
        notify = (*notify, *self.notify)
        if self.text and not self.req.quiet:
            return await _announce(it, self.req.channel, wait=True, notify=notify, **options)
        if notify and not (self.req and self.req.quiet):
            return await replies.addressed(it, partial(it.followup.send, wait=True), (), options, notify)
        return await it.followup.send(wait=True, **options)

    def attach(self, embed):
        if self.text and not cards.with_receipt(embed, self.text):
            self.notify = ()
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
            check()
            try:
                result = await send(*args, **options)
            except discord.HTTPException as error:
                refused = isinstance(error, discord.Forbidden) or (
                    notifications.addressed(options) and error.status in (403, 404))
                if not refused or not first or not it.response.is_done():
                    raise
                followup = True
            else:
                first = False
                return result
        # The failed send or a previous part may have outlived the link.
        check()
        return await it.followup.send(*args, wait=True, **options)

    return part


async def _announce(it, channel_id, *args, check=None, standalone=False, fallback_on_forbidden=False,
                    notify=(), **options):
    """Prefer a standalone post. Only an explicit HTTP refusal is safe to send again."""
    if notify:
        check = check or notifications.link_guard(it)
        send = partial(_announce, it, channel_id, check=check, standalone=standalone,
                       fallback_on_forbidden=fallback_on_forbidden)
        return await replies.addressed(it, send, args, options, notify, check)
    if check:
        check()
    if not it.response.is_done():
        if channel_id is not None and str(getattr(it, "channel_id", None)) != channel_id:
            raise DestinationChanged
        with notifications.attempt(options):
            return await it.response.send_message(*args, **options)
    channel = _announcement_channel(it, channel_id)
    if channel is None:
        with notifications.attempt(options):
            return await replies.sender(it)(*args, **options)
    payload = {k: v for k, v in options.items() if k not in ("ephemeral", "wait")}
    try:
        with notifications.attempt(payload):
            sent = await channel.send(*args, **payload)
    except (discord.HTTPException, OSError) as error:
        # The failed await can outlive the link or the presser's authority.
        status = getattr(error, "status", None)
        if status is None and not notifications.addressed(options):
            raise
        if standalone and not (fallback_on_forbidden and (
                status == 403 or status == 404 and notifications.addressed(options))):
            raise
        notifications.fallback(options, error)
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
        with notifications.attempt(options):
            return await it.followup.send(*args, **options)
    delivery.shown(it, public=True)
    return sent


async def campaign_target(it, path, targets):
    """Resolve one captured destination. The caller checks the link again at each send."""
    target, channel = await resolve_destination(it, [target for target, _ in targets])
    expected = dict(targets).get(target)
    if not expected:
        raise DestinationChanged
    with get_conn(path) as conn:
        guard_link(conn, target, expected=expected)
    return channel or _announcement_channel(it, target), target, expected
