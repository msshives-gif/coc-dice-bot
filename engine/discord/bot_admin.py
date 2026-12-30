"""The server's private /bot replies. No game owns these commands or buttons."""
import asyncio
from contextvars import Context
import secrets
import sqlite3
from typing import NamedTuple

import discord
from discord import app_commands

from engine import config, launch
from engine.discord import announcer, command_sets, confirm, game_free, merged, resolver, response_watch, tasks
from engine.storage import campaigns, connection
from engine.storage.bot_store import owners_of
from engine.text import limits

log = launch.logger(__name__)
_PREFIX = "bot:disable:"
_CHANNEL = "bot:channel"
_EXPIRED = ("This preview was used, expired or lost on restart. Nothing was changed. "
            "Someone with Manage Server can run /bot disable again.")


def _failure_note(client, guild, key):
    row = client.published.get(guild)
    kept = (row and not row.uncertain and client.known_roots.get(key)
            and any(key in owners_of(row.owners, name) for name in row.owners))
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
        ("channel", "Choose or clear this channel's game for commands."),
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
    return game_free.escaped(link.name)


def _shared(client, games):
    groups = merged.declarations(client, games)
    return ", ".join("/" + n for n in sorted(groups) if len(groups[n]) > 1)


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
        lines.append(game_free.english("no_games", None))
    default = client.server_default.get(guild)
    lines.append(f"Server default: {_title(client, default) if default else 'none'}.")
    links = resolver.active_links(client, it, here, parent)
    if isinstance(links, resolver.Refusal):
        lines.append(f"{links.title or 'Campaign links'} could not be checked just now. Try again in a moment.")
    else:
        key, reason, matches = resolver.channel_decision(client, guild, here, parent, links)
        if len(matches) == 1:
            for place, where in ((here, "This channel"), (parent, "The parent channel")):
                if (setting := client.channel_games.get(place)) and setting != key:
                    lines.append(f"{where}'s /bot channel setting ({_title(client, setting)}) is ignored "
                                 f"because the linked campaign {_campaign(matches[0])} takes precedence.")
        if reason == "link_disabled":
            lines.append(game_free.english(reason, _title(client, key), campaign=_campaign(matches[0])))
        elif reason == "failed":
            lines.append("This channel cannot play game commands until " + _title(client, key)
                         + " starts. Contact the person who runs the bot.")
        elif reason == "conflict":
            lines.append("A GM must resolve conflicting campaign links: " +
                         ", ".join(f"{_campaign(m)} ({_title(client, m.key)})" for m in matches) + ".")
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
            elif default:
                why = "the server default"
            else:
                why = "the only game on this server"
            lines.append(f"This channel plays {_title(client, key)} because of {why}.")
    lines.append("Commands: " + client.publisher.status(guild))
    if shared := _shared(client, games):
        lines.append(f"Shared commands: {shared}.")
    return "\n".join(lines)


def _room(client, games, key):
    choices = []
    for other in sorted(games):
        try:
            command_sets.guild_set(client, games - {other} | {key})
        except (merged.MergeRefused, command_sets.TooManyCommands):
            continue
        choices.append(_title(client, other))
    if not choices:
        return " Switching off just one game would not make room."
    return " Someone with Manage Server can use /bot disable first. Switch off " + " or ".join(choices) + "."


def _collision(client, games, key):
    title = _title(client, key)
    for other in sorted(games):
        tip = f" Someone with Manage Server can switch off {_title(client, other)} with /bot disable."
        if other not in client.started and other not in client.failed:
            return f"{other} is missing from the installation." + tip
        if other in client.failed:
            return (f"{_title(client, other)} failed to start on this bot, so its commands cannot be checked "
                    f"against {title}'s." + tip)
    try:
        command_sets.guild_set(client, games | {key})
    except merged.MergeRefused as exc:
        others = ", ".join(_title(client, k) for k in exc.keys if k != key)
        return f"{title} cannot share /{exc.name} with {others} here: {exc.reason}." + _room(client, games, key)
    except command_sets.TooManyCommands:
        return f"Adding {title} would exceed the server's command limit." + _room(client, games, key)


def _choose_channel(client, it, places, games, key):
    links = resolver.active_links(client, it, *places)
    if isinstance(links, resolver.Refusal):
        if links.reason == "busy":
            return False, game_free.english("busy", None)
        return False, (f"{links.title or 'Campaign links'} could not be checked just now. Nothing was changed. "
                       "Someone with Manage Channels can try again in a moment.")
    selected, reason, matches = resolver.channel_decision(client, str(it.guild_id), *places, links, choice=key)
    if reason == "failed":
        return True, (f"Choice saved, but this channel cannot play game commands until "
                      f"{_title(client, selected)} starts. Contact the person who runs the bot.")
    if reason == "conflict":
        return False, game_free.english(reason, None, campaigns="\n".join(
            f"{_campaign(m)} ({_title(client, m.key)})" for m in matches))
    if matches and selected != key:
        link = matches[0]
        title = _title(client, selected)
        if reason == "link_disabled":
            return False, game_free.english(reason, title, campaign=_campaign(link))
        return False, game_free.link_taken(title, link.name, link in links.get(places[0], ()))
    line = f"This channel now plays {_title(client, key)}."
    if matches:
        line += " The linked campaign already selects this game and takes precedence."
    if len(games) == 1:
        line += " This is the only game enabled on this server."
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
        if connection.busy(exc):
            raise
        return clears, "Campaign links could not be counted just now."
    return clears, f"Active campaigns linked on this server: {n}."


class _PreviewView(announcer.View):
    """Universal dispatch answers these buttons before any game admission."""

    def to_components(self):
        # Game-free controls have no game generation to stamp.
        return discord.ui.View.to_components(self)


def channel_menu(it):
    if not (it.permissions.manage_channels or it.permissions.administrator):
        return None
    games = it.client.server_games.get(str(it.guild_id), ())
    options = [discord.SelectOption(label=_title(it.client, k), value=k)
               for k in sorted(games) if k in it.client.started]
    if not options:
        return None
    view = _PreviewView(timeout=confirm.TIMEOUT)
    view.add_item(discord.ui.Select(custom_id=_CHANNEL, placeholder="Choose this channel's game", options=options))
    view.stop()
    return view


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
        line = f"{title} is on for this server. Its commands appear here shortly. /bot status shows when."
        if shared := _shared(client, games | {key}):
            line += (f" Shared commands ({shared}) follow each channel's game. "
                     "/bot status shows which game a channel plays.")
        return True, line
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
            and isinstance(data.get("custom_id"), str)
            and (data["custom_id"].startswith(_PREFIX) or data["custom_id"] == _CHANNEL))


def schedule(it):
    Context().run(tasks.schedule, _handle(it))


async def _request(client, it):
    if it.type is discord.InteractionType.autocomplete:
        return await game_free.reply(it)
    if not it.guild_id:
        return await game_free.reply(it, text=game_free._LINES["server"][0])
    guild = str(it.guild_id)
    code = None
    if is_button(it) and it.data["custom_id"] == _CHANNEL:
        values = it.data.get("values")
        if (it.data.get("component_type") != 3 or not isinstance(values, list) or len(values) != 1
                or not isinstance(values[0], str) or values[0] not in client.started):
            return await game_free.reply(it, text="This choice is unavailable. Use /bot channel to choose again.")
        action, key = "channel", values[0]
    elif is_button(it):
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
            reason = client.publisher.unavailable(guild)
            return await game_free.reply(it, text=game_free.english(reason, None))
        action, key = parsed
    places = resolver.location(it) if action in ("status", "channel") else None
    if action in ("status", "channel") and not places:
        return await game_free.reply(it, text=game_free._LINES["unrouted"][0])
    if action == "status":
        text = _status(client, it, guild, *places)
        if notice := client.publisher.global_notice():
            if len(text) + len(notice) + 1 > limits.MESSAGE:
                await game_free.reply(it, text=text)
                text = notice
            else:
                text += "\n" + notice
        return await game_free.reply(it, text=text)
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


@response_watch.measured("/bot")
async def _handle(it):
    try:
        await _request(it.client, it)
    except (Exception, SystemExit) as exc:
        critical = tasks.critical(it, exc)
        if isinstance(exc, TimeoutError) or connection.busy(exc):
            return await game_free.reply(it, "busy")
        if not critical:
            log.error("Server settings failed in guild %s (%s)", it.guild_id, type(exc).__name__)
        if isinstance(exc, sqlite3.Error):
            return await game_free.reply(it, text="The bot store is unavailable. Nothing was changed. "
                                                  "Contact the person who runs the bot.")
        await game_free.reply(it, text="I couldn't complete this request. Check /bot status or "
                                       "contact the person who runs the bot.")
