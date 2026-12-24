"""Deliver settled decisions and update each public or private copy independently."""
from engine.discord import announcer, controls, delivery, post_views, replies
from engine.discord.decisions import TIMEOUT, _ID, kind_for, legacy, read, read_in
from engine.storage.connection import get_conn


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


async def grey(it, path, view, *, message=None, expected=None, private=False, refresh=False):
    """Only change controls. Read every decision on this copy after any competing edit."""
    message = message or getattr(it, "message", None)
    if not message:
        return
    lock = (delivery.card_edit(it, path, it.channel_id) if private else
            delivery.edit_lock(path, it.channel_id, getattr(message, "id", None)))
    async with lock as edit:
        if view is None:
            if not getattr(message, "components", None) and hasattr(message, "fetch"):
                message = await message.fetch()
            if not getattr(message, "components", None):
                return
            view = announcer.View.from_message(message, timeout=TIMEOUT)
            view.stop()  # serialize only. Future presses must reach the router.
        view = post_views.shown_view(view)
        changes = []
        with get_conn(path) as tx:
            for item in getattr(view, "all_controls", view.children):
                key = _address(controls.bare(getattr(item, "custom_id", "") or ""))
                if not key or expected and key != expected:
                    continue
                row = read_in(tx, key)
                kind = kind_for(row)
                if not kind or row.status == "open" or str(row.channel) != str(it.channel_id):
                    continue
                if not private and kind.validate:
                    try:
                        kind.validate(tx, row, it.channel_id)
                    except announcer.DestinationChanged:
                        return  # The result went privately. Leave this public copy alone.
                label = kind.read_label(row) if kind.read_label else None
                if refresh or (label and item.label != label) or (not label and not item.disabled):
                    changes.append((item, item.label, item.disabled, label))
        if changes:
            for item, _, _, label in changes:
                item.disabled = not label
                if label:
                    item.label = label
            try:
                if private:
                    await edit(view=view)
                else:
                    await message.edit(view=view)
            except BaseException:
                for item, label, disabled, _ in changes:
                    item.label, item.disabled = label, disabled
                raise


async def grey_original(it, path, key):
    """A related answer can close a decision on another verified public post."""
    ask = read(path, key)
    if not ask or not ask.message or str(ask.channel) != str(it.channel_id):
        return
    where = (ask.snapshot or {}).get("delivery") or {}
    if (where.get("visibility"), where.get("channel"), where.get("message")) != (
            "public", ask.channel, ask.message):
        return
    await grey_public(it, path, key, ask.channel, ask.message)


async def grey_public(it, path, key, channel, post):
    """A game can also have recorded a second public copy in the same channel."""
    if (str(channel) != str(it.channel_id)
            or str(getattr(getattr(it, "message", None), "id", None)) == str(post)):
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
        view = None
    await grey(it, path, view, message=message, expected=key)
