"""Choose a campaign channel and look up the primary GM."""
from __future__ import annotations

from functools import wraps
from typing import Optional

import discord
from discord import app_commands

from engine.discord import replies
from engine.config import GAME
from engine.launch import logger
from engine.storage import campaigns
from engine.storage.channel_links import in_channel, linked_channel
from engine.storage.connection import get_conn
from engine.text.i18n import render
from engine.table.console_text import mention


THREADS = (discord.ChannelType.public_thread, discord.ChannelType.private_thread, discord.ChannelType.news_thread)
FORUMS = (discord.ChannelType.forum, discord.ChannelType.media)
LINKABLE = (discord.ChannelType.text, discord.ChannelType.news, *FORUMS, *THREADS)


class LinkTarget(app_commands.Transformer):
    """Keep the interaction's resolved IDs even if the bot has no cached channel."""
    @property
    def type(self):
        return discord.AppCommandOptionType.channel

    @property
    def channel_types(self):
        return list(LINKABLE)

    async def transform(self, interaction, value):
        return value


async def channel_scope(interaction):
    """A cache miss normally still gives us a Thread built from the interaction payload.
    Use the ID, not Thread.parent, which requires the parent to be cached too.
    """
    channel = getattr(interaction, "channel", None)
    here = getattr(interaction, "channel_id", None)
    kind = getattr(channel, "type", None)
    thread = kind in THREADS
    parent = getattr(channel, "parent_id", None) if thread else None
    if not GAME.campaign_gm_role:
        return in_channel(here, parent, thread=thread)
    if here and not parent and getattr(interaction, "guild_id", None) and (
            isinstance(channel, discord.PartialMessageable) or thread):
        client = getattr(interaction, "client", None)
        if GAME.commands.cast_actions and getattr(client, "db_path", None):
            # No possible inherited link: even a cold, inaccessible thread can play standalone.
            with get_conn(client.db_path) as conn:
                if not campaigns.may_inherit(conn, interaction.guild_id):
                    return in_channel(here, None, thread=thread)
        if client is not None:
            try:
                # Controls that can defer do so in the dispatcher. A form
                # opener still needs its initial response after this lookup.
                resolved = await _resolve(client, here)
                thread = thread or getattr(resolved, "type", None) in THREADS
                parent = getattr(resolved, "parent_id", None) if thread else None
            except (discord.HTTPException, discord.InvalidData, PermissionError):
                logger(__name__).warning("Could not resolve channel %s", here, exc_info=True)
    if thread and not parent:
        path = getattr(getattr(interaction, "client", None), "db_path", None)
        if not path:
            return None
        with get_conn(path) as conn:
            if not linked_channel(conn, here):
                return None
    return in_channel(here, parent, thread=thread)


async def _resolve(client, here):
    cached = client.get_channel(here)
    if cached is not None and not isinstance(cached, discord.PartialMessageable):
        return cached
    return await client.fetch_channel(here)


def at_channel(index, *, autocomplete=True):
    """Scope entry points outside the command, button and modal dispatcher."""
    def decorate(callback):
        @wraps(callback)
        async def wrapped(*args, **kwargs):
            it = args[index] if len(args) > index else kwargs["interaction"]
            scope = await channel_scope(it)
            if scope is None:
                if autocomplete:
                    return []
                path = getattr(getattr(it, "client", None), "db_path", None)
                return await replies.private(it, render("channel_unresolved", replies.language(path, it)))
            with scope:
                return await callback(*args, **kwargs)
        return wrapped
    return decorate


def post_channels(db_path: str, campaign_id: int, here: Optional[object]) -> list[str]:
    """Stay here for a local action. Otherwise snapshot the links in posting order, even before ending."""
    if not GAME.campaign_gm_role:
        return []
    with get_conn(db_path) as conn:
        link = linked_channel(conn, here)
        if link and link[0] == int(campaign_id):
            return [str(here)]
        return campaigns.channels(conn, campaign_id)


async def destination(interaction, targets):
    """None means use the interaction. Never send to a forum or invent a post in it."""
    _, channel = await resolve_destination(interaction, targets)
    return channel


async def resolve_destination(interaction, targets):
    """Keep the exact link key used for the lookup, even for an interaction response."""
    for target in targets:
        if str(getattr(interaction, "channel_id", None)) == target:
            if getattr(getattr(interaction, "channel", None), "type", None) in FORUMS:
                continue
            return target, None
        client = getattr(interaction, "client", None)
        if client is None:
            break
        try:
            channel = client.get_channel(int(target)) or await client.fetch_channel(int(target))
        except (discord.HTTPException, discord.InvalidData, PermissionError):
            continue
        if (str(getattr(channel, "id", target)) == target and getattr(channel, "type", None) not in FORUMS
                and callable(getattr(channel, "send", None))):
            return target, channel
    raise LookupError("no linked message channel")


def gm_mention(conn, campaign_id: int) -> str:
    """The primary GM's mention ('' when the campaign has none)."""
    user = primary_gm_id(conn, campaign_id)
    return mention(user) if user is not None else ""


def primary_gm_id(conn, campaign_id: int):
    from engine.table.pings import primary_gm
    return primary_gm(conn, campaign_id)
