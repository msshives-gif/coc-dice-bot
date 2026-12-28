"""Select a control's game before admission and a command's game before invocation."""

import discord
from discord import app_commands

from engine import launch
from engine.discord import announcer, bot_admin, game_free, merged, replies, resolver, tasks
from engine.discord.resolver import Refusal
from engine.game import Game
from engine.storage.bot_store import owners_of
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


def _leaf(data):
    path = data["name"]
    while (options := data.get("options")) and options[0]["type"] in (1, 2):
        if len(options) != 1:
            raise ValueError("Unexpected sibling of a selected subcommand")
        data = options[0]
        path += " " + data["name"]
    return path, data


def _off_leaf(client, it, enabled, path):
    # Discord may still show a subcommand unique to a game just switched off.
    name = it.data["name"]
    for key, commands in client.game_commands.items():
        root = commands.roots.get(name)
        if key not in enabled and isinstance(root, app_commands.Group):
            if any(c.qualified_name == path for c in root.walk_commands()):
                return gate(client, it, key)
    return Refusal("stale")


def command(client, it) -> Game | Refusal | tuple[str, ...]:
    """Only raw Discord data is safe here. The first command lookup can be cached."""
    if (current := launch.peek()) is not None:
        log.error("Refused interaction %s in game %s (unrouted)", it.id, current.key)
        return Refusal("unrouted")
    if it.guild_id is None:
        return Refusal("server")
    data = it.data if isinstance(it.data, dict) else {}
    name = data.get("name")
    if data.get("type") != 1 or not isinstance(name, str):
        return Refusal("stale")
    guild = str(it.guild_id)
    enabled = client.server_games.get(guild, ())
    games = merged.declarations(client, enabled, name).get(name, {})
    owners = tuple(games)
    row = client.published.get(guild)
    if row:
        if row.uncertain or not owners or owners_of(row.owners, name) != owners:
            return Refusal("stale")
    elif client.is_ready() or client.get_guild(it.guild_id) or guild in client.publisher.removed:
        return Refusal("stale")
    if not owners:
        if not any(k in enabled for k in client.failed):
            for key, commands in client.game_commands.items():
                if name in commands.roots:
                    return gate(client, it, key)
        return Refusal("stale")
    path, node = _leaf(data)
    if len(owners) == 1:
        key, = owners
        selected = gate(client, it, key)
        if isinstance(selected, Refusal):
            return selected
        own = games[key][1]
        for part in path.split()[1:]:
            own = next((o for o in own.get("options", ()) if o["name"] == part and o["type"] in (1, 2)), None)
            if own is None:
                return _off_leaf(client, it, enabled, path)
        if any(o["type"] in (1, 2) for o in own.get("options", ())):
            return Refusal("stale")
        # A confirmed replacement does not invalidate a packet already in flight.
        refusal = _validate(it, selected, path, node, own)
        if refusal and refusal.reason in ("missing", "unknown_option"):
            client.publisher.stale(it.guild_id)
        return refusal or selected
    try:
        layout = merged.merge(name, games)
    except merged.MergeRefused:
        return Refusal("stale")
    if path not in layout.leaves:
        return _off_leaf(client, it, enabled, path)
    leaf = layout.leaves[path]
    it.extras["merged_leaf"] = leaf
    if len(leaf.own) == 1:
        return gate(client, it, next(iter(leaf.own)))
    if path == "campaign create":
        choices = [o for o in node.get("options", ()) if o["name"] == "game"]
        if choices:
            option = choices[0]
            if (len(choices) != 1 or option["type"] != 3 or not isinstance(option.get("value"), str)
                    or option["value"] not in leaf.own):
                return Refusal("bad_option", fields=dict(option="game"))
            return gate(client, it, option["value"])
    return tuple(leaf.own)


def _titles(client, keys):
    return ", ".join(client.titles.get(k, k) for k in sorted(keys))


def _choice_list(param, current):
    needle = str(current).casefold()
    return [app_commands.Choice(**item) for item in param.get("choices", ())
            if needle in item["name"].casefold() or needle in str(item["value"]).casefold()][:25]


def _check_value(param, option, title, *, switch=False, check_limits=True):
    value, name = option.get("value"), option["name"]
    kind = param["type"]
    if switch and kind == 5 and option["type"] == 4:
        if type(value) is not int or value not in (0, 1):
            return Refusal("switch", title, dict(option=name))
        option["value"] = value = bool(value)
    else:
        # JSON booleans are not numbers.
        allowed = {4: (int,), 5: (bool,), 10: (int, float)}.get(kind, (str,))
        if (option["type"] != kind or not isinstance(value, allowed)
                or isinstance(value, bool) and kind != 5):
            return Refusal("bad_option", fields=dict(option=game_free.escaped(name)))
    if not check_limits:
        return
    choices = param.get("choices")
    if choices and not any(value == item["value"] for item in choices):
        values = ", ".join(game_free.escaped(c["value"]) for c in choices)
        return Refusal("choices", title, dict(option=name, values=values))
    for bound, label in (("min_value", "at least"), ("max_value", "at most"),
                         ("min_length", "at least"), ("max_length", "at most")):
        if bound in param:
            length = bound.endswith("length")
            number = len(value) if length else value
            limit = param[bound]
            outside = number < limit if bound.startswith("min") else number > limit
            if outside:
                text = f"{label} {limit}" + (" characters long" if length else "")
                return Refusal("bound", title, dict(option=name, limit=text))


def fit(it, game, leaf):
    """Validate presence before defaults and before discord.py builds a Namespace."""
    path, node = _leaf(it.data)
    return _validate(it, game, path, node, leaf.own[game.key], leaf)


def _validate(it, game, path, node, declaration, leaf=None):
    """Only a merged declaration may accept aliases, convert switches or rewrite the packet."""
    params = {p["name"]: p for p in declaration.get("options", ())}
    completing = it.type is discord.InteractionType.autocomplete
    # A root unique to the installation has no widened limits. Keep its own range errors.
    check_limits = leaf is not None or any(
        k != game.key and it.data["name"] in commands.roots for k, commands in it.client.game_commands.items())
    supplied = {}
    for raw in node.get("options", ()):
        name = raw["name"]
        if leaf and name == "game" and path == "campaign create" and len(leaf.own) > 1:
            continue  # Consumed and validated by the router.
        own = leaf.accepted.get(name, {}).get(game.key) if leaf else (name if name in params else None)
        if not own:
            if completing and leaf and name in leaf.declared:
                if raw.get("focused"):
                    return Refusal("unrouted")
                continue
            if not leaf or name not in leaf.declared:
                return Refusal("unknown_option", fields=dict(option=game_free.escaped(name), path=path))
            games = _titles(it.client, leaf.declared[name])
            return Refusal("foreign", game.title, dict(option=name, games=games))
        if own in supplied:
            previous = supplied[own]
            if previous["name"] == name or (not completing and (
                    type(previous["value"]) is not type(raw["value"]) or previous["value"] != raw["value"])):
                return Refusal("different", fields=dict(first=previous["name"], second=name))
        if not supplied.get(own, {}).get("focused"):
            supplied[own] = raw
    if not completing:
        for name, param in params.items():
            if param.get("required") and name not in supplied:
                published = next(n for n, keys in leaf.declared.items()
                                 if keys.get(game.key) == name) if leaf else name
                return Refusal("missing", game.title, dict(option=published, path=path))
    rewritten = []
    for own, raw in supplied.items():
        param = params[own]
        item = raw.copy()
        # During completion even an unfocused number can still be partial text.
        if not completing:
            switch = leaf and raw["name"] in leaf.switches
            if reason := _check_value(param, item, game.title, switch=switch, check_limits=check_limits):
                return reason
        elif raw.get("focused") and not param.get("autocomplete"):
            choices = _choice_list(param, raw["value"]) if leaf else []
            return Refusal("unrouted", fields=dict(choices=choices))
        item.update(name=own, type=param["type"])
        rewritten.append(item)
    if leaf:
        node["options"] = rewritten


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
                if selected.reason == "nogame":
                    games = self.client.server_games[str(it.guild_id)]
                    path, _ = _leaf(it.data)
                    if path == "help":
                        selected = Refusal("help_games", fields=dict(games=_titles(self.client, games)))
                    else:
                        selected = Refusal("create_game" if path == "campaign create" else "choose_game")
                    menu = None if it.type is discord.InteractionType.autocomplete else bot_admin.channel_menu(it)
                    return await game_free.reply(it, selected.reason, view=menu, **(selected.fields or {}))
                elif selected.reason == "not_here":
                    selected = Refusal("no_leaf", selected.title,
                                       dict(path=_leaf(it.data)[0], games=_titles(self.client, owners)))
                await game_free.reply(it, selected.reason, selected.title, **(selected.fields or {}))
            else:
                self._invoke(it, selected)
        except (Exception, SystemExit) as exc:
            failure(it, exc)
            await game_free.reply(it)

    def _invoke(self, it, game):
        if leaf := it.extras.pop("merged_leaf", None):
            try:
                answer = fit(it, game, leaf)
            except (Exception, SystemExit) as exc:
                failure(it, exc, "Command fit")
                answer = Refusal("unrouted")
            if answer:
                if answer.reason == "stale":
                    self.client.publisher.stale(it.guild_id)
                return game_free.schedule(it, *answer)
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
