"""Select a control's game before admission and a command's game before invocation."""

import discord
from discord import app_commands

from engine import launch
from engine.discord import announcer, bot_admin, game_free, replies, resolver, tasks
from engine.discord.resolver import Refusal
from engine.game import Game
from engine.storage.generation import MARKER


log = launch.logger(__name__)


def gate(client, it, key: str) -> Game | Refusal:
    if it.guild_id is None:
        reason = "server"
    else:
        reason = resolver.blocked(key, client.is_started(key), client.failed, client.server_games.get(str(it.guild_id), ()))
        if reason is None:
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


def command(client, it) -> Game | Refusal | tuple[str, ...]:
    """Only raw Discord data is safe here. The first command lookup can be cached."""
    if (current := launch.peek()) is not None:
        log.error("Refused interaction %s in game %s (unrouted)", it.id, current.key)
        return Refusal("unrouted")
    if it.guild_id is None:
        reason = "server"
    else:
        data = it.data if isinstance(it.data, dict) else {}
        name = data.get("name")
        if data.get("type") == 1 and isinstance(name, str):
            guild = str(it.guild_id)
            enabled = client.server_games.get(guild, ())
            known = tuple(key for key in client.started if name in client.game_commands[key].roots)
            owners = tuple(key for key in known if key in enabled)
            # A shared spelling can carry a different game's options. Check the
            # last confirmed declaration before even scheduling a resolver read.
            row = client.published.get(guild)
            if row:
                owner = row.owners.get(name)
                if row.uncertain or owner not in enabled or (owners and owners != (owner,)):
                    return Refusal("stale")
            elif client.is_ready() or client.get_guild(it.guild_id) or guild in client.publisher.removed:
                return Refusal("stale")
            if len(owners) == 1:
                return gate(client, it, owners[0])
            if owners:
                return owners
            for key in client.failed:
                if (key in enabled and (not row or owner == key)
                        and any(root["name"] == name for root in client.known_roots.get(key, ()))):
                    return gate(client, it, key)
            if known and not row and not any(key in enabled for key in client.failed):
                return gate(client, it, known[0])
        reason = "stale"
    log.info("Refused interaction %s for unknown game (%s)", it.id, reason)
    return Refusal(reason)


def failure(it, exc, step="Routing"):
    if not tasks.critical(it, exc):
        log.error("%s failed for interaction %s (%s)", step, it.id, type(exc).__name__)


def _autocomplete(command):
    # discord.py catches and discards even callback failures inside CommandTree._call.
    # Keep its checks, namespace, cog binding and sender, but handle failures before that catch.
    invoke = command._invoke_autocomplete

    async def checked(it, name, namespace):
        try:
            if not any(p.display_name == name and p.autocomplete for p in command.parameters):
                it.client.publisher.stale(it.guild_id)
                return await game_free.reply(it, "stale")
            await invoke(it, name, namespace)
        except (Exception, SystemExit) as exc:
            failure(it, exc, "Autocomplete")
            if not it.response.is_done():
                await game_free.reply(it)

    return checked


def guard_autocomplete(commands):
    """Install once on the universal client's detached commands, never on the library class."""
    for root in commands.roots.values():
        for leaf in root.walk_commands() if isinstance(root, app_commands.Group) else (root,):
            if isinstance(leaf, app_commands.Command):
                leaf._invoke_autocomplete = _autocomplete(leaf)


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
        try:
            if isinstance(interaction.data, dict) and interaction.data.get("name") == "bot":
                return bot_admin.schedule(interaction)
            selected = command(self.client, interaction)
            if isinstance(selected, Refusal):
                if selected.reason == "stale":
                    self.client.publisher.stale(interaction.guild_id)
                game_free.schedule(interaction, *selected)
            elif isinstance(selected, tuple):
                tasks.schedule(self._route(interaction, selected))
            elif resolver.location(interaction) is None:
                game_free.schedule(interaction)
            else:
                self._invoke(interaction, selected)
        except (Exception, SystemExit) as exc:
            failure(interaction, exc)
            game_free.schedule(interaction)

    async def _route(self, it, owners):
        try:
            selected = await resolver.resolve(self.client, it, owners)
            if isinstance(selected, Refusal):
                await game_free.reply(it, selected.reason, selected.title, **(selected.fields or {}))
            else:
                self._invoke(it, selected)
        except (Exception, SystemExit) as exc:
            failure(it, exc)
            await game_free.reply(it)

    def _invoke(self, it, game):
        with launch.using(game):
            it.extras["routed_game"] = game.key
            tasks.schedule(self._run_command(it))

    async def _run_command(self, it):
        # Mirror discord.py's CommandTree._from_interaction wrapper inside the task boundary.
        try:
            try:
                await self._call(it)
            except app_commands.AppCommandError as error:
                await self._dispatch_error(it, error)
        except (Exception, SystemExit) as exc:
            failure(it, exc, "Command invocation")
            await game_free.reply(it)

    async def on_error(self, interaction, error):
        try:
            if tasks.critical(interaction, error):
                return await game_free.reply(interaction)
            if isinstance(error, (app_commands.CommandNotFound, app_commands.CommandSignatureMismatch)):
                self.client.publisher.stale(interaction.guild_id)
                return await game_free.reply(interaction, "stale")
            original = getattr(error, "original", error)
            if launch.peek() is None or isinstance(original, launch.NoGame):
                failure(interaction, original)
                return await game_free.reply(interaction)
            if interaction.type is discord.InteractionType.autocomplete:
                return await game_free.reply(interaction)
            await replies.reply_error(interaction, original, self.client.db_path)
        except (Exception, SystemExit) as exc:
            failure(interaction, exc, "Error reply")
            await game_free.reply(interaction)
