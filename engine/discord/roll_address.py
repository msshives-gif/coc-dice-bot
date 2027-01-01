"""Public roll addresses connect journal entries to messages in their original channel."""
from __future__ import annotations

import discord

from engine.table import results


def original(it, tx, number):
    """Only the public address in this channel can ever become an edit target."""
    dest = str(it.channel_id)
    mid = results.post_id(tx, number, dest)
    if mid is None:
        return None
    return public_message(it, dest, mid)


def public_message(it, dest, mid):
    """Resolve a saved public address in its original channel."""
    channel = getattr(it, "channel", None)
    if str(it.channel_id) != dest:
        raise LookupError("Different roll channel")
    if not hasattr(channel, "get_partial_message"):
        lookup = getattr(getattr(it, "client", None), "get_partial_messageable", None)
        channel = lookup(it.channel_id) if lookup else None
    if not hasattr(channel, "get_partial_message") or str(channel.id) != dest:
        raise LookupError("Unavailable roll channel")
    return channel.get_partial_message(int(mid))


def public_address(channel, message):
    """Check the returned message against the intended destination of a public send."""
    dest = getattr(getattr(message, "channel", None), "id", None) or getattr(message, "channel_id", channel)
    if (getattr(getattr(message, "flags", None), "ephemeral", False) or str(dest) != str(channel)
            or not getattr(message, "id", None) or dest is None):
        return None
    return str(dest), str(message.id)


async def read_for_edit(message, channel):
    """Read a public partial under its edit lock. The caller rechecks the link after this await."""
    if isinstance(getattr(message, "content", None), str):
        return message
    address = public_address(channel, message)
    if address and hasattr(message, "fetch"):
        try:
            post = await message.fetch()
        except (LookupError, OSError, discord.DiscordException, discord.http.aiohttp.ClientError):
            return None
        if public_address(channel, post) == address:
            return post


def remember(path, channel, number, message, match=None, **metadata):
    """Called only for the result of a public send, never a copy or a recovery."""
    address = public_address(channel, message)
    if not address or not results.note_post(path, match, number, *address, **metadata):
        raise RuntimeError("Could not associate the roll message")
