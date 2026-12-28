"""The server's private /bot replies. No game owns these commands or buttons."""
import asyncio
from contextvars import Context
import secrets
import sqlite3
from typing import NamedTuple

import discord
from discord import app_commands

from engine import config, launch
from engine.discord import announcer, command_sets, confirm, game_free, resolver, tasks
from engine.storage import campaigns

log = launch.logger(__name__)
_PREFIX = "bot:disable:"
_EXPIRED = ("This preview was used, expired or lost on restart. Nothing was changed. "
            "Someone with Manage Server can run /bot disable again.")
_BUSY = "The bot store is busy. Try again in a moment. Nothing was changed."


def _failure_note(client, guild, key):
    row = client.published.get(guild)
    kept = row and not row.uncertain and key in row.owners.values() and client.known_roots.get(key)
    return (("Its commands here report the failure. " if kept else "") +
            "Its campaign links cannot be checked. Contact the person who runs the bot.")


def declaration(client, enabled):
    root = app_commands.Group(name="bot", description="See or change this server's games and commands.")

    @root.command(description="See the games, this channel's settings and command updates.")
    async def status(it):
        raise RuntimeError("Only the universal router handles /bot.")

    choices = [app_commands.Choice(name=client.titles.get(key, key), value=key) for key in enabled]
    if len(choices) > 24 or any(len(c.name) > 100 or len(c.value) > 100 or c.value == "-" for c in choices):
        raise config.ConfigurationError("The installation does not fit the /bot game choices.")
    for name, description in (
        ("enable", "Switch a game on for this server."),
        ("disable", "Preview what switching a game off would clear."),
        ("channel", "Choose or clear this channel's game for shared commands."),
        ("default", "Choose or clear the default game for this server."),
    ):
        extra = [app_commands.Choice(name="Clear", value="-")] if name in ("channel", "default") else []

        @root.command(name=name, description=description)
        @app_commands.describe(game="Which game?")
        @app_commands.choices(game=choices + extra)
        async def change(it, game: str):
            raise RuntimeError("Only the universal router handles /bot.")

    size = command_sets.command_size(root.to_dict(client.tree))
    if size > command_sets.MAX_CHARACTERS:
        raise command_sets.CommandTooLarge(root.name, size)
    return root


def _parse(client, guild, data):
    options = data.get("options")
    if type(data.get("type")) is not int or data["type"] != 1 or not isinstance(options, list) or len(options) != 1:
        return None
    sub = options[0]
    if not isinstance(sub, dict) or set(sub) - {"name", "type", "options"}:
        return None
    action = sub.get("name")
    if type(sub.get("type")) is not int or sub["type"] != 1 or not isinstance(action, str):
        return None
    leaf = client.admin_root.get_command(action)
    args = sub.get("options", [])
    if not leaf or not isinstance(args, list):
        return None
    if action == "status":
        return (action, None) if not args else None
    if len(args) != 1 or not isinstance(args[0], dict):
        return None
    arg = args[0]
    if set(arg) != {"name", "type", "value"} or arg["name"] != "game" or type(arg["type"]) is not int or arg["type"] != 3:
        return None
    if action == "disable":
        _, choices = command_sets.admin_payload(client, client.server_games.get(guild, ()))
        if isinstance(arg["value"], str) and arg["value"] in choices:
            return action, arg["value"]
    elif any(c.value == arg["value"] for c in leaf.get_parameter("game").choices):
        return action, None if arg["value"] == "-" else arg["value"]


def _title(client, key):
    return client.titles.get(key, key)


def _campaign(link):
    return discord.utils.escape_mentions(discord.utils.escape_markdown(link.name, ignore_links=False))


def _status(client, it, guild, here, parent):
    games = client.server_games.get(guild, ())
    playable = any(k in client.started for k in games)
    lines = []
    for key in sorted(games):
        line = f"{_title(client, key)} is on"
        if key in client.failed:
            line += ", but its start-up failed. " + _failure_note(client, guild, key)
        elif key not in client.started:
            line += ", but it is missing from this installation. Someone with Manage Server can use /bot disable."
        else:
            line += "."
        lines.append(line)
    if not games:
        lines.append("No games are on. Someone with Manage Server can use /bot enable.")
    default = client.server_default.get(guild)
    lines.append(f"Server default: {_title(client, default) if default else 'none'}.")
    links = resolver.active_links(client, it, here, parent)
    if isinstance(links, resolver.Refusal):
        lines.append(f"{links.title or 'Campaign links'} could not be checked just now. Try again in a moment.")
    else:
        active = {}
        for place in (here, parent):
            for link in links.get(place, ()):
                if link.key in games:
                    active.setdefault(place, []).append(link)
                else:
                    where = "here" if place == here else "on the parent channel"
                    lines.append(f"Campaign {_campaign(link)} is linked {where}. Its game, {_title(client, link.key)}, "
                                 "is off on this server, so the link does nothing until that game is on again.")
        key, reason, matches = resolver.decide(
            here, parent, links=active, preferences=client.channel_games, default=default,
            enabled=games, started=client.started, failed=client.failed, owners=games)
        if reason == "conflict":
            lines.append("A GM must resolve conflicting campaign links: " +
                         ", ".join(f"{_campaign(m)} ({_title(client, m.key)})" for m in matches) + ".")
        elif reason == "nogame" and len(games) == 1 and playable:
            lines.append(f"This channel plays {_title(client, next(iter(games)))}, the only game on this server.")
        elif reason == "nogame" and playable:
            lines.append("This channel has no game. Someone with Manage Channels can choose one with /bot channel.")
        elif reason in ("disabled", "absent"):
            place = next((p for p in (here, parent) if client.channel_games.get(p) == key), None)
            if place is None:
                lines.append("Someone with Manage Server can clear the default with /bot default game: Clear.")
            else:
                where = "here" if place == here else "on the parent channel"
                lines.append(f"This channel cannot use {_title(client, key)}. Someone with Manage Channels "
                             f"can use /bot channel game: Clear {where}.")
        elif not reason:
            if matches:
                why = f"the linked campaign {_campaign(matches[0])}"
            elif here in client.channel_games:
                why = "this channel's choice"
            elif parent in client.channel_games:
                why = "the parent channel's choice"
            else:
                why = "the server default"
            lines.append(f"This channel plays {_title(client, key)} because of {why}.")
    lines.append("Commands: " + client.publisher.status(guild))
    return "\n".join(lines)


def _collision(client, games, key):
    title = _title(client, key)
    tip = " Someone with Manage Server can switch the other game off first with /bot disable."
    for other in sorted(games):
        if other not in client.started and other not in client.failed:
            return f"{other} is missing from the installation." + tip
        if other in client.failed:
            return (f"{_title(client, other)} failed to start on this bot, so its commands cannot be checked "
                    f"against {title}'s." + tip)
    try:
        command_sets.guild_set(client, games | {key})
    except command_sets.MergeNeeded as exc:
        others = sorted({k for keys in exc.conflicts.values() for k in keys if k != key})
        names = ", ".join("/" + n for n in exc.conflicts)
        return f"{title} shares {names} with {', '.join(_title(client, k) for k in others)}." + tip
    except command_sets.TooManyCommands:
        return f"Adding {title} would exceed the server's command limit." + tip


def _choose_channel(client, it, places, games, key):
    links = resolver.active_links(client, it, *places)
    if isinstance(links, resolver.Refusal):
        return False, (f"{links.title or 'Campaign links'} could not be checked just now. Nothing was changed. "
                       "Someone with Manage Channels can try again in a moment.")
    for place in places:
        for link in links.get(place, ()):
            if link.key != key:
                title = _title(client, link.key)
                where = "here" if place == places[0] else "on the parent channel"
                line = (f"Campaign {_campaign(link)} ({title}) is linked {where}. A linked campaign decides "
                        "this channel's game, so this choice would do nothing. Its GM must remove the link first.")
                if link.key not in games:
                    line += f" {title} is off on this server. Ask someone with Manage Server to switch it on first."
                return False, line
    line = f"This channel now plays {_title(client, key)} for commands two games share."
    if links:
        line += " The linked campaign already selects this game and takes precedence."
    if len(games) == 1:
        line += " With one game on this server, every command already goes to it."
    return True, line


class Preview(NamedTuple):
    actor: int
    guild: str
    game: str
    default: bool
    channels: frozenset[str]


def _terms(it, guild, key, rows):
    return Preview(it.user.id, guild, key, rows.default == key,
                   frozenset(c for c, game in rows.channels.items() if game == key))


def _counts(client, it, preview):
    key, guild = preview.game, preview.guild
    count = len(preview.channels)
    clears = f"{count} channel choice{'s' if count != 1 else ''} and " + (
        "the server default" if preview.default else "no server default")
    if key in client.failed:
        return clears, "This game failed to start. " + _failure_note(client, guild, key)
    if key not in client.started:
        return clears, "This game is missing from the installation. Its campaign links cannot be checked."
    try:
        n = resolver.read(client, client.started[key], campaigns.active_on_server, guild)
    except (sqlite3.Error, OSError, config.ConfigurationError) as exc:
        tasks.critical(it, exc, key=key)
        return clears, "Campaign links could not be counted just now."
    return clears, f"Active campaigns linked on this server: {n}."


class _PreviewView(announcer.View):
    """Universal dispatch answers these buttons before any game admission."""

    def to_components(self):
        # Game-free controls have no game generation to stamp.
        return discord.ui.View.to_components(self)


async def _preview(client, it, guild, key):
    rows = client.store.preview(guild)
    title = _title(client, key)
    if key not in rows.games:
        return await game_free.reply(it, text=f"{title} is already off on this server.")
    preview = _terms(it, guild, key, rows)
    clears, note = _counts(client, it, preview)
    code = _PREFIX + secrets.token_hex(16)
    client.previews[code] = preview
    asyncio.get_running_loop().call_later(confirm.TIMEOUT, client.previews.pop, code, None)
    view = _PreviewView(timeout=confirm.TIMEOUT)
    for button in confirm.buttons("Confirm", "Cancel", danger=True, codes=(code, code + ":cancel")):
        view.add_item(button)
    view.stop()  # Serialize the buttons without registering a second dispatcher.
    text = (f"Switch off {title} for this server? This clears {clears}. Switching it back on will not restore "
            f"those choices. Campaigns, links and sheets stay untouched. {note}")
    await game_free.reply(it, text=text, view=view)


def forget(client, guild, key=None):
    """Old previews must never apply after a rejoin or a fresh enablement."""
    for token, other in list(client.previews.items()):
        if other.guild == guild and (key is None or other.game == key):
            del client.previews[token]


def _apply(client, it, tx, action, key, places, code):
    games, title = tx.before.games, _title(client, key)
    if action == "disable":
        preview = client.previews.pop(code, None)
        if not preview or key not in games or preview != _terms(it, tx.guild, key, tx.before):
            return False, "The settings or preview changed. Nothing was changed. Run /bot disable again."
        clears, note = _counts(client, it, preview)
        tx.disable(key)
        return True, (f"{title} is off for this server. Its commands leave shortly. Cleared {clears}. "
                      f"Campaigns, links and sheets stay untouched and work again when it is on. {note}")
    if key in client.failed:
        return False, f"{title} failed to start. Contact the person who runs the bot."
    if action == "enable":
        if key in games:
            return False, f"{title} is already on for this server."
        if reason := _collision(client, games, key):
            return False, reason
        tx.enable(key)
        return True, f"{title} is on for this server. Its commands appear here shortly. /bot status shows when."
    if key and key not in games:
        return False, f"{title} is off on this server. Someone with Manage Server can use /bot enable first."
    if action == "default":
        tx.choose(key)
        return True, (f"Channels with no campaign link and no choice of their own play {title}."
                      if key else "The server default is cleared.")
    line = "This channel's choice is cleared."
    if key:
        ok, line = _choose_channel(client, it, places, games, key)
        if not ok:
            return False, line
    tx.choose(key, places[0])
    return True, line


def is_button(it):
    data = it.data
    return (it.type is discord.InteractionType.component and isinstance(data, dict)
            and isinstance(data.get("custom_id"), str) and data["custom_id"].startswith(_PREFIX))


def schedule(it):
    Context().run(tasks.schedule, _handle(it))


async def _request(client, it):
    if it.type is discord.InteractionType.autocomplete:
        return await game_free.reply(it)
    if not it.guild_id:
        return await game_free.reply(it, text=game_free._LINES["server"][0])
    guild = str(it.guild_id)
    code = None
    if is_button(it):
        custom = it.data["custom_id"]
        code = custom.removesuffix(":cancel")
        preview = client.previews.get(code)
        if not preview or preview.guild != guild or it.data.get("component_type") != 2:
            return await game_free.reply(it, text=_EXPIRED)
        if preview.actor != it.user.id:
            return await game_free.reply(it, text="Only the person who asked can answer this preview.")
        if custom != code:
            client.previews.pop(code)
            return await game_free.reply(it, text="Cancelled. Nothing was changed.")
        action, key = "disable", preview.game
    else:
        parsed = _parse(client, guild, it.data)
        if parsed is None:
            client.publisher.stale(guild)
            return await game_free.reply(it, text=game_free._LINES["stale"][0])
        action, key = parsed
    places = resolver.location(it) if action in ("status", "channel") else None
    if action in ("status", "channel") and not places:
        return await game_free.reply(it, text=game_free._LINES["unrouted"][0])
    if action == "status":
        return await game_free.reply(it, text=_status(client, it, guild, *places))
    perms = it.permissions
    channel = action == "channel"
    if not (perms.administrator or (perms.manage_channels if channel else perms.manage_guild)):
        need = "Manage Channels here" if channel else "Manage Server"
        return await game_free.reply(it, text=f"You need {need} for this. Anyone can use /bot status.")
    if action == "disable" and not code:
        return await _preview(client, it, guild, key)
    async with client.store.writer() as db:
        with client.store.change(db, guild, it.user.id) as tx:
            changed, text = _apply(client, it, tx, action, key, places, code)
        if changed:
            client.refresh_choices(tx)
            if action == "disable":
                forget(client, guild, key)
            client.publisher.changed(guild, games=action in ("enable", "disable"))
    await game_free.reply(it, text=text)


async def _handle(it):
    try:
        await _request(it.client, it)
    except (Exception, SystemExit) as exc:
        critical = tasks.critical(it, exc)
        if isinstance(exc, TimeoutError) or getattr(exc, "sqlite_errorcode", None) in (
                sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return await game_free.reply(it, text=_BUSY)
        if not critical:
            log.error("Server settings failed in guild %s (%s)", it.guild_id, type(exc).__name__)
        if isinstance(exc, sqlite3.Error):
            return await game_free.reply(it, text="The bot store is unavailable. Nothing was changed. "
                                                  "Contact the person who runs the bot.")
        await game_free.reply(it, text="I couldn't complete this request. Check /bot status or "
                                       "contact the person who runs the bot.")
