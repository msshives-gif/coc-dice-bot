"""Deliver settled decisions and update each public or private copy independently."""
from contextlib import contextmanager

import discord

from engine.discord import announcer, sheet_receipts, controls, delivery, post_views, replies
from engine.discord.decision_types import TIMEOUT, available, read_in
from engine.discord.decisions import View, _ID, kind_for, legacy, read
from engine.storage import questions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx


async def publish(it, path, ask, lang, channel, link, *, notify=(), guard=None):
    """One verified public copy of a stored decision. Never retry an uncertain send."""
    view = View(path, [ask], lang)
    text = kind_for(ask).draw(ask, None, lang).text
    with get_conn(path) as tx:
        sheet_receipts.guard_link(tx, ask.channel, expected=link)
        current = read_in(tx, ask.key)
        if current.status != "open":
            return
    target = channel or getattr(it, "channel", None)

    def check():
        if guard:
            guard()
        with get_conn(path) as tx:
            sheet_receipts.guard_link(tx, ask.channel, expected=link)
            fresh = read_in(tx, ask.key)
            if fresh.status != "open" or fresh.message != current.message:
                raise sheet_receipts.DestinationChanged

    async def send(part, **options):
        if target is None and not hasattr(it, "channel") and str(it.channel_id) == ask.channel:
            return await it.followup.send(part, wait=True, **options)
        if str(getattr(target, "id", None)) != ask.channel:
            raise sheet_receipts.DestinationChanged
        return await target.send(part, **options)

    sent = await replies.send_parts(send, send, text, view, check=check, track=False,
                                    notify=() if current.message else notify, ping_it=it, ping_channel=target,
                                    allowed_mentions=discord.AllowedMentions.none())
    with get_conn(path) as conn, one_tx(conn) as tx:
        questions.posted(tx, ask.key, str(sent.id), ask.channel, delivery=("public", None))
    post_views.hold(view, sent)


async def grey_saved(it, path, key, lang):
    """Disable a standalone public decision, even from another channel or after restart."""
    ask = read(path, key)
    if not ask or ask.status == "open" or not ask.message:
        return
    where = ask.snapshot.get("delivery") or {}
    if (where.get("visibility"), where.get("channel"), where.get("message")) != (
            "public", ask.channel, ask.message):
        return
    await replies.defer_private(it)
    async with delivery.edit_lock(path, ask.channel, ask.message):
        message = getattr(it, "message", None)
        if str(getattr(message, "id", None)) != ask.message:
            held = post_views.held(int(ask.message))
            message = getattr(held, "message", None)
            if message is None:
                channel = it.client.get_partial_messageable(int(ask.channel))
                message = channel.get_partial_message(int(ask.message))
        await message.edit(view=View(path, [ask], lang), allowed_mentions=discord.AllowedMentions.none())


async def update_post(it, path, key, lang, text, link):
    """Replace a single public decision with the result and its disabled choices."""
    ask = read(path, key)
    if not ask or ask.status == "open" or not ask.message:
        raise LookupError("No settled post")
    where = ask.snapshot.get("delivery") or {}
    if (where.get("visibility"), where.get("channel"), where.get("message")) != (
            "public", ask.channel, ask.message):
        raise sheet_receipts.DestinationChanged
    message = getattr(it, "message", None)
    if str(getattr(message, "id", None)) != ask.message:
        held = post_views.held(int(ask.message))
        message = getattr(held, "message", None)
        if message is None:
            channel = it.client.get_partial_messageable(int(ask.channel))
            message = channel.get_partial_message(int(ask.message))
    async with delivery.edit_lock(path, ask.channel, ask.message):
        with get_conn(path) as tx:
            sheet_receipts.guard_link(tx, ask.channel, expected=link,
                                 parent=ask.snapshot.get("thread", {}).get(ask.channel))
        await message.edit(content=text, view=View(path, [ask], lang),
                           allowed_mentions=discord.AllowedMentions.none())


def matches(it, ask, kind, choice, code):
    message = getattr(it, "message", None)
    if message is None:
        return False
    rows = getattr(message, "components", None)
    if not controls.on_message(it, code):
        return False
    if ask.status == "open" and not any(
            controls.bare(getattr(item, "custom_id", None) or "") == code and not item.disabled
            for row in rows for item in row.children):
        return False
    post = getattr(message, "id", None)
    if kind.public_post:
        return (not replies.on_private_control(it) and str(it.channel_id) == ask.channel
                and post is not None and str(post) == ask.message)
    # An ephemeral copy is bound by Discord to its recipient and bears the
    # original id. It never inherits the public message's address.
    if replies.on_private_control(it) or post is None or ask.message is None:
        return True
    return str(post) == str(ask.message) or bool(kind.address and kind.address(ask, choice, post))


async def present(it, path, ask, view, kind, done, lang, *, stale=None):
    async def show():
        private = getattr(getattr(getattr(it, "message", None), "flags", None), "ephemeral", False)
        settled = stale is not None or not done.pending
        errors = []

        async def attempt(work):
            try:
                await work
            except Exception as exc:
                errors.append(exc)

        if private and settled:
            await attempt(grey(it, path, view, private=True))
        if stale:
            await attempt(replies.private(it, f"⚠️ {stale}"))
        else:
            await attempt(kind.present(it, path, ask, done, lang))
            for related in done.related:
                await attempt(grey_original(it, path, related))
        if settled:
            if private:
                await attempt(grey_original(it, path, ask.key))
            else:
                await attempt(grey(it, path, view))
        if errors:
            raise errors[0]
    return await replies.committed(it, show(), path=path)


def _address(code):
    if match := _ID.fullmatch(code):
        return int(match[1])
    for prefix, _, reader in legacy():
        if code.startswith(prefix):
            return reader(code)


def serialized(message, *, timeout=TIMEOUT):
    """An edit from wire components must leave future presses to the router."""
    if getattr(message, "components", None):
        view = announcer.View.from_message(message, timeout=timeout)
        view.stop()
        return view


def _states(tx, view, channel, message, private, expected, subject, lang, refresh):
    for item in getattr(view, "all_controls", view.children):
        code = controls.bare(getattr(item, "custom_id", "") or "")
        key = _address(code)
        if not key or expected and key != expected:
            continue
        row = read_in(tx, key)
        kind = kind_for(row)
        if not kind or subject and (row.kind, row.subject) != subject:
            continue
        if channel is not None and str(row.channel) != str(channel):
            continue
        if kind.revisited and lang:
            match = _ID.fullmatch(code)
            name = match[2] if match else None
            if not match and kind.old:
                name = (kind.old.identify or kind.old.choice)(code, message, row)
            choice = next((c for c in kind.draw(row, None, lang).choices if c.key == name), None)
            if not choice:
                continue
            closed = not available(tx, kind, row)
            label = (choice.settled_label if closed else None) or choice.label
            disabled = choice.disabled or closed or bool(kind.expired and kind.expired(tx, row))
        else:
            if row.status == "open":
                continue
            if not private and kind.validate:
                kind.validate(tx, row, channel)
            label = kind.read_label(row) if kind.read_label else None
            disabled, label = not label, label or item.label
        if refresh or (item.label, item.disabled) != (label, disabled):
            yield item, item.label, item.disabled, label, disabled


@contextmanager
def refreshed(path, view, channel, message, *, private=False, expected=None, subject=None, lang=None, refresh=False):
    """Under the post lock, reconcile just its decisions. Restore live controls on edit failure."""
    with get_conn(path) as tx:
        changes = list(_states(tx, view, channel, message, private, expected, subject, lang, refresh)) if view else []
    try:
        for item, _, _, label, disabled in changes:
            item.label, item.disabled = label, disabled
        yield bool(changes)
    except BaseException:
        for item, label, disabled, _, _ in changes:
            item.label, item.disabled = label, disabled
        raise


async def grey(it, path, view, *, message=None, expected=None, private=False, refresh=False):
    """Only change controls. Read every decision on this copy after any competing edit."""
    message = message or getattr(it, "message", None)
    if not message:
        return
    if not it.response.is_done() and (not private or (
            view is None and not getattr(message, "components", None) and hasattr(message, "fetch"))):
        await it.response.defer()
    lock = (delivery.card_edit(it, path, it.channel_id) if private else
            delivery.edit_lock(path, it.channel_id, getattr(message, "id", None)))
    async with lock as edit:
        if view is None:
            if not getattr(message, "components", None) and hasattr(message, "fetch"):
                message = await message.fetch()
            view = serialized(message)
        try:
            view = post_views.shown_view(view)
            with refreshed(path, view, it.channel_id, message, private=private, expected=expected,
                           refresh=refresh) as changed:
                if changed:
                    if private:
                        await edit(view=view)
                    else:
                        await message.edit(view=view)
        except sheet_receipts.DestinationChanged:
            return


def public_original(it, path, key):
    """A related answer can close a decision on another verified public post."""
    ask = read(path, key)
    if not ask or not ask.message or str(ask.channel) != str(it.channel_id):
        return
    where = (ask.snapshot or {}).get("delivery") or {}
    if (where.get("visibility"), where.get("channel"), where.get("message")) != (
            "public", ask.channel, ask.message):
        return
    return ask.message


async def grey_original(it, path, key):
    if post := public_original(it, path, key):
        await grey_public(it, path, key, it.channel_id, post)


async def grey_public(it, path, key, channel, post):
    """A game can also have recorded a second public copy in the same channel."""
    if (str(channel) != str(it.channel_id)
            or str(getattr(getattr(it, "message", None), "id", None)) == str(post)):
        return
    message = public_message(it, channel, post)
    if message:
        await grey(it, path, post_views.held(int(post)), message=message, expected=key)


def public_message(it, channel, post):
    """Resolve an already verified public address, with or without a live view."""
    if not post or str(channel) != str(it.channel_id):
        return
    view = post_views.held(int(post))
    if view and getattr(view, "message", None):
        message = view.message
    else:
        partial = getattr(getattr(it, "channel", None), "get_partial_message", None)
        if partial is None:
            resolve_channel = getattr(getattr(it, "client", None), "get_partial_messageable", None)
            if not resolve_channel:
                return
            partial = resolve_channel(int(channel)).get_partial_message
        message = partial(int(post))
    if (str(getattr(message, "id", None)) == str(post)
            and str(getattr(getattr(message, "channel", None), "id", channel)) == str(channel)
            and not getattr(getattr(message, "flags", None), "ephemeral", False)):
        return message
