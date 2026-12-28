"""Select a control's game before admission. Commands stay offline until routed."""
from typing import NamedTuple

import discord
from discord import app_commands

from engine import launch
from engine.discord import announcer, game_free
from engine.game import Game
from engine.storage.generation import MARKER


log = launch.logger(__name__)


class Refusal(NamedTuple):
    reason: str
    title: str | None = None


def gate(client, it, key: str) -> Game | Refusal:
    if it.guild_id is None:
        reason = "server"
    elif not client.is_started(key):
        reason = "failed" if key in client.failed else "absent"
    elif key not in client.server_games.get(str(it.guild_id), ()):
        reason = "disabled"
    else:
        return client.started[key]
    log.info("Refused interaction %s for %s (%s)", it.id, key, reason)
    return Refusal(reason, client.titles.get(key))


def control(client, it) -> Game | Refusal:
    custom = it.data.get("custom_id") if isinstance(it.data, dict) else None
    marker = custom[:1] if isinstance(custom, str) else ""
    key = client.markers.get(marker)
    if key is None:
        reason = "earlier" if marker == MARKER else "unknown"
        log.info("Refused interaction %s for unknown game (%s)", it.id, reason)
        return Refusal(reason)
    current = launch.peek()
    if current is not None and client.started.get(key) is not current:
        log.error("Refused interaction %s for %s in game %s", it.id, key, current.key)
        return Refusal("unrouted")
    return gate(client, it, key)


class UniversalTree(announcer.Tree):
    def __init__(self, client):
        super().__init__(client, fallback_to_global=False)

    def get_command(self, name, *, guild=None, type=discord.AppCommandType.chat_input):
        if guild is None and type is discord.AppCommandType.chat_input:
            return self.client.game_commands[launch.current().key].roots.get(name)
        return super().get_command(name, guild=guild, type=type)

    def _get_app_command_options(self, data):
        # Interaction.command and .namespace can be evaluated by a game-free timer.
        name = data["name"]
        if launch.peek() is None or (command := self.get_command(name)) is None:
            raise app_commands.CommandNotFound(name, [])
        parents = []
        options = data.get("options", [])
        while options and options[0].get("type") in (1, 2):
            parents.append(name)
            option = options[0]
            name = option["name"]
            command = command._get_internal_command(name)
            if command is None:
                raise app_commands.CommandNotFound(name, parents)
            options = option.get("options", [])
        if isinstance(command, app_commands.Group):
            raise app_commands.CommandSignatureMismatch(command)
        return command, options

    def _from_interaction(self, interaction):
        game_free.schedule(interaction)
