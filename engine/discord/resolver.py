"""Choose a game for a shared slash command, without running any game's handlers."""
from contextlib import closing
from pathlib import Path
import sqlite3
from typing import NamedTuple

import discord

from engine import config, launch
from engine.discord import channels, tasks
from engine.game import Game
from engine.storage import campaigns, connection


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


def decide(here, parent, *, links, preferences, default, enabled, started, failed, owners):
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
        if key in enabled:
            return Decision(key, "failed")
    for place in (here, parent):
        if place is not None and place in preferences:
            return check(preferences[place])
    return check(default) if default is not None else Decision(None, "nogame")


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
    with launch.using(game), closing(connection.connect_read_only(Path(client.db_path))) as conn:
        # Waiting even briefly here queues every game's replies behind each keystroke.
        conn.execute("PRAGMA busy_timeout=0")
        return query(conn, *args)


def active_links(client, it, here, parent):
    links = {}
    for key, game in client.started.items():
        if not game.campaign_gm_role:
            continue
        try:
            rows = read(client, game, campaigns.active_links, here, parent)
        except Exception as exc:
            if tasks.critical(it, exc, key=key):
                return Refusal("unrouted")
            if not isinstance(exc, (sqlite3.Error, OSError, config.ConfigurationError)):
                raise
            log.warning("Cannot check %s for interaction %s (%s)", key, it.id, type(exc).__name__)
            return Refusal("unreadable", game.title)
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
    key, reason, matches = decide(
        here, parent, links=links, preferences=client.channel_games,
        default=client.server_default.get(guild), enabled=client.server_games.get(guild, ()),
        started=client.started, failed=client.failed, owners=owners)
    if reason is None:
        return client.started[key]
    if reason == "conflict":
        log.error("Conflicting links for interaction %s: %s", it.id, [(m.key, m.campaign_id) for m in matches])
        names = "\n".join(f"{m.name} ({client.titles[m.key]})" for m in matches)
        return Refusal(reason, fields=dict(campaigns=names))
    known = key in client.started or key in client.failed
    log.info("Refused interaction %s for %s (%s)", it.id, key if known else "-", reason)
    fields = {}
    if reason == "link_disabled":
        fields["campaign"] = matches[0].name
    if reason == "not_here":
        fields["name"] = it.data["name"]
    return Refusal(reason, client.titles.get(key), fields)
