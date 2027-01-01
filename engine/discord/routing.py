"""Select a control's game before admission and a command's game before invocation."""

import discord
from discord import app_commands

from engine import launch
from engine.discord import announcer, bot_admin, game_free, merged, replies, resolver, response_watch, tasks
from engine.discord.resolver import Refusal
from engine.game import Game
from engine.storage.bot_store import owners_of
from engine.storage.generation import MARKER


log = launch.logger(__name__)


def gate(client, it, key: str) -> Game | Refusal:
    if it.guild_id is None:
        reason = "server"
    elif not (enabled := client.server_games.get(str(it.guild_id))):
        reason = "no_games"
    else:
        reason = resolver.blocked(key, client.is_started(key), client.failed, enabled)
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


def _declared_leaf(root, path):
    for part in path.split()[1:]:
        root = next((o for o in root.get("options", ()) if o["name"] == part and o["type"] in (1, 2)), None)
        if root is None:
            return None
    if not any(o["type"] in (1, 2) for o in root.get("options", ())):
        return root


def _off_leaf(client, it, enabled, path):
    # A separate launch can leave an entire command behind, or just one subcommand.
    if any(k in client.failed and k not in client.known_roots for k in enabled):
        # A game without a saved declaration might also own this path.
        return Refusal(client.publisher.unavailable(str(it.guild_id)))
    name = it.data["name"]
    off = (client.started.keys() | client.failed.keys()).difference(enabled)
    games = merged.declarations(client, off, name).get(name, {})
    matches = [key for key, (_, root, _) in games.items() if _declared_leaf(root, path)]
    if matches:
        title = client.titles.get(matches[0]) if len(matches) == 1 else None
        return Refusal("disabled", title)
    fallback = Refusal(client.publisher.unavailable(str(it.guild_id)))
    if path.count(" ") == 1 and it.type is discord.InteractionType.application_command:
        it.extras["missing_leaf"] = path.split()[1]
    return fallback


async def _suggest_group(client, it, fallback):
    """Suggest a unique current path in the selected game, without invoking a stale command."""
    try:
        # Resolving the channel reads campaign databases. Only do it for a possible hint.
        name = it.extras["missing_leaf"]
        suggestions = {}
        for key in client.started.keys() & client.server_games.get(str(it.guild_id), ()):
            paths = [leaf.qualified_name for root in client.game_commands[key].roots.values()
                     if isinstance(root, app_commands.Group) for leaf in root.walk_commands()
                     if isinstance(leaf, app_commands.Command) and leaf.name == name]
            if len(paths) == 1:
                suggestions[key] = paths[0]
        if suggestions:
            game = await resolver.resolve(client, it, client.started)
            if not isinstance(game, Refusal) and game.key in suggestions:
                return await game_free.reply(it, "other_group", game.title, path=suggestions[game.key])
    except (Exception, SystemExit) as exc:
        failure(it, exc)
    await game_free.reply(it, fallback.reason, fallback.title, **(fallback.fields or {}))


def command(client, it) -> Refusal | tuple[str, ...]:
    """Only raw Discord data is safe here. The first command lookup can be cached."""
    if (current := launch.peek()) is not None:
        log.error("Refused interaction %s in game %s (unrouted)", it.id, current.key)
        return Refusal("unrouted")
    if it.guild_id is None:
        return Refusal("server")
    guild = str(it.guild_id)
    enabled = client.server_games.get(guild, ())
    if not enabled:
        return Refusal("no_games")
    data = it.data if isinstance(it.data, dict) else {}
    name = data.get("name")
    if data.get("type") != 1 or not isinstance(name, str):
        return Refusal(client.publisher.unavailable(guild))
    path, _ = _leaf(data)
    games = merged.declarations(client, enabled, name).get(name, {})
    owners = tuple(games)
    if not owners:
        return _off_leaf(client, it, enabled, path)
    row = client.published.get(guild)
    if row:
        published = owners_of(row.owners, name)
        if row.uncertain or published != owners:
            if published and not row.uncertain:
                client.publisher.stale(guild)
            return Refusal(client.publisher.unavailable(guild))
    elif client.is_ready() or client.get_guild(it.guild_id) or guild in client.publisher.removed:
        return Refusal(client.publisher.unavailable(guild))
    if len(owners) == 1 and not (path == "campaign join" and merged.shared_join(client, enabled)):
        key, = owners
        own = _declared_leaf(games[key][1], path)
        if own is None:
            return _off_leaf(client, it, enabled, path)
        it.extras["native_leaf"] = own
        return owners
    try:
        layout = merged.merge(name, games)
    except merged.MergeRefused:
        return Refusal(client.publisher.unavailable(guild))
    if path not in layout.leaves:
        return _off_leaf(client, it, enabled, path)
    leaf = layout.leaves[path]
    it.extras["merged_leaf"] = leaf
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


def _creation_game(it, owners, selected):
    """Only an empty channel choice can be filled by the shared creation option."""
    if isinstance(selected, Refusal) and selected.reason != "nogame":
        return selected
    path, node = _leaf(it.data)
    if path != "campaign create":
        return selected
    choices = [o for o in node.get("options", ()) if o["name"] == "game"]
    if not choices:
        if isinstance(selected, Refusal):
            selectors = {game.creation_selector for key, game in it.client.started.items()
                         if key in owners and game.creation_selector}
            choices = [o for o in node.get("options", ()) if o["name"] in selectors]
            leaf = it.extras["merged_leaf"]
            if len(choices) == 1:
                rule = choices[0]
                matches = [key for key, own in leaf.declared.get(rule["name"], {}).items()
                           for param in leaf.own[key]["options"] if param["name"] == own
                           and param["type"] == rule["type"]
                           and any(c["value"] == rule.get("value") for c in param.get("choices", ()))]
                if (len(matches) == 1 and matches[0] in it.client.started
                        and it.client.started[matches[0]].creation_selector == rule["name"]):
                    return gate(it.client, it, matches[0])
        return selected
    option = choices[0]
    if (len(choices) != 1 or option["type"] != 3 or not isinstance(option.get("value"), str)
            or option["value"] not in owners):
        return Refusal("bad_option", fields=dict(option="game"))
    if isinstance(selected, Refusal):
        return gate(it.client, it, option["value"])
    if option["value"] != selected.key:
        return Refusal("other_game", selected.title)
    return selected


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
            if leaf and path == "campaign join" and raw["name"] == merged.JOIN_OPTION:
                if not item["value"].strip():
                    return Refusal("bad_option", fields=dict(option=raw["name"]))
                it.extras["join_option"] = raw["name"]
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


def _autocomplete_types(client, data):
    """Only log names and type numbers present in the public declarations."""
    if not client.autocomplete_left:
        return
    client.autocomplete_left -= 1
    try:
        path, node = _leaf(data)
        declarations = set()
        for commands in client.game_commands.values():
            root = commands.roots.get(data["name"])
            if root:
                for leaf in root.walk_commands() if isinstance(root, app_commands.Group) else (root,):
                    if isinstance(leaf, app_commands.Command) and leaf.qualified_name == path:
                        declarations.update(p.display_name for p in leaf.parameters)
                        declarations.update(leaf.extras.get("merge", {}).get("published_as", {}).values())
                        if path == "campaign create":
                            declarations.add("game")
        if not declarations:
            return
        focused, parts = "-", []
        for option in node.get("options", ()):
            name = option["name"]
            if name not in declarations:
                continue
            if option.get("focused") is True:
                focused = name
            kind = type(option.get("value"))
            value_type = kind.__name__ if kind in (str, int, float, bool) else "missing"
            number = option.get("type")
            if type(number) is int and 3 <= number <= 11:
                parts.append(f"{name}={number}/{value_type}")
        log.info("Autocomplete /%s focused=%s options=%s", path, focused, " ".join(parts))
    except Exception:
        log.warning("Could not inspect autocomplete types.")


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
            if interaction.type is discord.InteractionType.autocomplete:
                _autocomplete_types(self.client, interaction.data)
            with response_watch.running("routing"):
                selected = command(self.client, interaction)
            if isinstance(selected, Refusal) and "missing_leaf" in interaction.extras:
                tasks.schedule(_suggest_group(self.client, interaction, selected))
            elif isinstance(selected, Refusal):
                game_free.schedule(interaction, *selected)
            else:
                tasks.schedule(self._route(interaction, selected))
        except (Exception, SystemExit) as exc:
            failure(interaction, exc)
            game_free.schedule(interaction)

    @response_watch.measured("routing")
    async def _route(self, it, owners):
        try:
            selected = await resolver.resolve(self.client, it, owners)
            if len(owners) > 1 and it.data["name"] == "campaign":
                selected = _creation_game(it, owners, selected)
            if isinstance(selected, Refusal):
                if selected.reason == "nogame":
                    games = self.client.server_games[str(it.guild_id)]
                    path, _ = _leaf(it.data)
                    if path == "help":
                        selected = Refusal("help_games", fields=dict(games=_titles(self.client, games)))
                    elif path == "campaign create" and len(owners) > 1:
                        selected = Refusal("choose_creation_game")
                    else:
                        selected = Refusal("choose_game")
                    menu = None if it.type is discord.InteractionType.autocomplete else bot_admin.channel_menu(it)
                    return await game_free.reply(it, selected.reason, view=menu, **(selected.fields or {}))
                elif selected.reason == "not_here":
                    selected = Refusal("no_leaf", selected.title,
                                       dict(path=_leaf(it.data)[0], games=_titles(self.client, owners),
                                            **selected.fields))
                await game_free.reply(it, selected.reason, selected.title, **(selected.fields or {}))
            else:
                self._invoke(it, selected)
        except (Exception, SystemExit) as exc:
            failure(it, exc)
            await game_free.reply(it)

    def _invoke(self, it, game):
        try:
            if leaf := it.extras.pop("merged_leaf", None):
                answer = fit(it, game, leaf)
            else:
                path, node = _leaf(it.data)
                answer = _validate(it, game, path, node, it.extras.pop("native_leaf"))
                if answer and answer.reason in ("missing", "unknown_option"):
                    self.client.publisher.stale(it.guild_id)
        except (Exception, SystemExit) as exc:
            failure(it, exc, "Command fit")
            answer = Refusal("unrouted")
        if answer:
            return game_free.schedule(it, *answer)
        with launch.using(game):
            it.extras["routed_game"] = game.key
            path, _ = _leaf(it.data)
            root = self.client.game_commands[game.key].roots[it.data["name"]]
            if isinstance(root, app_commands.Group):
                path = next((leaf.qualified_name for leaf in root.walk_commands()
                             if leaf.qualified_name == path), root.name)
            else:
                path = root.name
            it.extras["entry"] = "autocomplete" if it.type is discord.InteractionType.autocomplete else "/" + path
            tasks.schedule(self._run_command(it))

    @response_watch.measured(lambda self, it: it.extras["entry"])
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
                reason = self.client.publisher.unavailable(str(interaction.guild_id))
                return await game_free.reply(interaction, reason)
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
