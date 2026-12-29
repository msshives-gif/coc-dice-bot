"""Choose a game for a slash command, without running any game's handlers."""
from contextlib import closing
from contextvars import Context
from pathlib import Path
import sqlite3
from typing import NamedTuple

import discord

from engine import config, launch
from engine.discord import channels, game_free, response_watch, tasks
from engine.errors import InvalidState
from engine.game import Game
from engine.storage import campaigns, connection
from engine.storage.channel_links import thread_parent


log = launch.logger(__name__)


class Refusal(NamedTuple):
    reason: str
    title: str | None = None
    fields: dict | None = None


def blocked(key, is_started, failed, enabled):
    """The same gate applies to a marker, a name, a live link and a preference."""
    if not is_started:
        return "failed" if key in failed else "absent"
    if key not in enabled:
        return "disabled"
    return None


class Link(NamedTuple):
    key: str
    campaign_id: int
    name: str


class Decision(NamedTuple):
    key: str | None
    reason: str | None = None
    links: tuple[Link, ...] = ()


def decide(here, parent, *, links, preferences, default, enabled, started, failed, owners, without_campaigns=()):
    """Choose the highest occupied rank first. A refusal there is final."""
    def check(key, matches=()):
        reason = blocked(key, key in started, failed, enabled)
        if reason == "disabled" and matches:
            reason = "link_disabled"
        if reason is None and key not in owners:
            reason = "not_here"
        return Decision(key, reason, matches)

    for place in (here, parent):
        if place is not None and (matches := links.get(place)):
            if len(matches) > 1:
                return Decision(None, "conflict", tuple(matches))
            return check(matches[0].key, tuple(matches))
    # A failed game's links cannot safely be inspected.
    for key in failed:
        if key in enabled and key not in without_campaigns:
            return Decision(key, "failed")
    for place in (here, parent):
        if place is not None and place in preferences:
            return check(preferences[place])
    if default is not None:
        return check(default)
    return check(next(iter(enabled))) if len(enabled) == 1 else Decision(None, "nogame")


def channel_decision(client, guild, here, parent, links, *, owners=None, choice=None):
    enabled = client.server_games.get(guild, ())
    preferences = client.channel_games
    if choice is not None:
        preferences = {**preferences, here: choice}
    return decide(here, parent, links=links, preferences=preferences, default=client.server_default.get(guild),
                  enabled=enabled, started=client.started, failed=client.failed,
                  owners=enabled if owners is None else owners, without_campaigns=client.without_campaigns)


def location(it):
    """Admit only the complete channel shapes channel_scope can use without a lookup."""
    here, channel = it.channel_id, it.channel
    kind = getattr(channel, "type", None)
    thread = kind in channels.THREADS
    parent = getattr(channel, "parent_id", None) if thread else None
    if here is None or kind is None or isinstance(channel, discord.PartialMessageable) or (thread and not parent):
        log.warning("Incomplete channel for interaction %s", it.id)
        return None
    return str(here), str(parent) if parent else None


def read(client, game, query, *args):
    with launch.using(game), response_watch.running("links"), closing(connection.connect_read_only(Path(client.db_path))) as conn:
        # Waiting even briefly here queues every game's replies behind each keystroke.
        conn.execute("PRAGMA busy_timeout=0")
        return query(conn, *args)


def scan_links(client):
    by_channel = {}
    for key, game in client.started.items():
        if not game.campaign_gm_role:
            continue
        try:
            for channel in read(client, game, campaigns.active_channels):
                by_channel.setdefault(channel, []).append(key)
        except (sqlite3.Error, OSError, config.ConfigurationError) as exc:
            log.error("Cannot scan campaign links for %s (%s)", key, type(exc).__name__)
    for channel, keys in by_channel.items():
        if len(keys) > 1:
            log.error("Channel %s linked in multiple games: %s", channel, sorted(keys))


def allow_default_override(manage_channels):
    """Policy for a link that would change the game selected by the server default."""
    return manage_channels


def guard_link(client, key, guild, channel, parent, conn, manage_channels, *, creating=False):
    """Check inside the caller's transaction. No game context crosses the file boundary."""
    here = str(channel)
    parent = str(parent) if parent else thread_parent(here)
    enabled = client.server_games.get(str(guild), ())
    links = active_links(client, None, here, parent, writer=key)
    for place in (here, parent):
        for link in links.get(place, ()):
            title = client.titles[link.key]
            if link.key not in enabled:
                raise InvalidState(game_free.english("link_disabled", title, campaign=game_free.escaped(link.name)))
            raise InvalidState(game_free.link_taken(title, link.name, place == here))
    # Disabling keeps links. An unavailable description leaves ownership unknown.
    for other in client.failed:
        if other not in client.without_campaigns:
            raise InvalidState(game_free.english("failed", client.titles.get(other, other)))
    for place in (here, parent):
        chosen = client.channel_games.get(place)
        if chosen and chosen != key:
            raise InvalidState(game_free.link_chosen(client.titles.get(chosen, chosen), place == here))
    # A link outlives a startup failure. Protect the configured default even during downtime.
    default = client.server_default.get(str(guild))
    if default in enabled and default != key and not allow_default_override(manage_channels):
        if any(client.channel_games.get(place) == key for place in (here, parent)):
            return
        if parent and campaigns.linked(conn, parent):
            return
        raise InvalidState(game_free.link_default(client.titles[default], creating=creating))


def active_links(client, it, here, parent, *, writer=None):
    links = {}
    for key, game in client.started.items():
        if key == writer or not game.campaign_gm_role:
            continue
        try:
            args = client, game, campaigns.active_links, here, parent
            rows = Context().run(read, *args) if writer else read(*args)
        except Exception as exc:
            if writer and connection.busy(exc):
                raise
            if writer and isinstance(exc, (sqlite3.Error, OSError, config.ConfigurationError)):
                raise InvalidState(game_free.link_unavailable(game.title)) from None
            if not writer and tasks.critical(it, exc, key=key):
                return Refusal("unrouted")
            if not isinstance(exc, (sqlite3.Error, OSError, config.ConfigurationError)):
                raise
            log.warning("Cannot check %s for interaction %s (%s)", key, it.id, type(exc).__name__)
            # A readable disabled link still blocks play. Never guess when writing a new link.
            if key not in client.server_games.get(str(it.guild_id), ()):
                continue
            return Refusal("busy") if connection.busy(exc) else Refusal("unreadable", game.title)
        for place, campaign_id, name in rows:
            links.setdefault(place, []).append(Link(key, campaign_id, name))
    return links


async def resolve(client, it, owners) -> Game | Refusal:
    place = location(it)
    if place is None:
        return Refusal("unrouted")
    here, parent = place
    links = active_links(client, it, here, parent)
    if isinstance(links, Refusal):
        return links

    guild = str(it.guild_id)
    key, reason, matches = channel_decision(client, guild, here, parent, links, owners=owners)
    if reason is None:
        return client.started[key]
    if reason == "conflict":
        log.error("Conflicting links for interaction %s: %s", it.id, [(m.key, m.campaign_id) for m in matches])
        names = "\n".join(f"{game_free.escaped(m.name)} ({client.titles[m.key]})" for m in matches)
        return Refusal(reason, fields=dict(campaigns=names))
    known = key in client.started or key in client.failed
    log.info("Refused interaction %s for %s (%s)", it.id, key if known else "-", reason)
    fields = {}
    if reason == "link_disabled":
        fields["campaign"] = game_free.escaped(matches[0].name)
    if reason == "not_here":
        other = client.started[key].command_counterparts.get(it.data["name"])
        fields["suggestion"] = f" Use /{other} here." if other else ""
    return Refusal(reason, client.titles.get(key), fields)
