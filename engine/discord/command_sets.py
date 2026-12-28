"""Build commands once per game and select a server's roots without registering them."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType, SimpleNamespace

from discord import app_commands

from engine.config import ConfigurationError
from engine.discord import announcer

Root = app_commands.Command | app_commands.Group
MAX_CHARACTERS = 8000
MAX_ROOTS = 100


class _DetachedTree(announcer.Tree):
    def add_command(self, command, **options):
        # A game declares one set. Only the server projection decides where it goes.
        if (not isinstance(command, (app_commands.Command, app_commands.Group))
                or options.get("guild") or options.get("guilds") or getattr(command, "_guild_ids", None) is not None
                or options.get("override")):
            raise TypeError("Expected a new slash command without a server assignment.")
        super().add_command(command, **options)


class Builder:
    """Callbacks retain this target, so resolve client properties at request time."""

    def __init__(self, client, cogs):
        self._client = client
        # discord.py attaches its sole tree to the connection state. Give this
        # collector its own state, no HTTP transport and only registration methods.
        tree = _DetachedTree(SimpleNamespace(http=None, _connection=SimpleNamespace(_command_tree=None)))
        self.tree = SimpleNamespace(command=tree.command, add_command=tree.add_command,
                                    get_command=tree.get_command, get_commands=tree.get_commands)
        for cog in cogs:
            group = cog.app_command
            for root in (group,) if group is not None else cog.get_app_commands():
                tree.add_command(root)

    def __getattr__(self, name):
        return getattr(self._client, name)


def command_size(data: dict) -> int:
    """Count the longest spelling of each field, including nested options and choices."""
    size = 0
    for field in ("name", "description", "value"):
        if field in data:
            translations = data.get(field + "_localizations") or {}
            size += max(len(str(value)) for value in (data[field], *translations.values()))
    return size + sum(command_size(child) for key in ("options", "choices") for child in data.get(key, ()))


class CommandTooLarge(ConfigurationError):
    """Only public command facts belong here. The startup wall shows them verbatim."""

    def __init__(self, name: str, size: int):
        super().__init__(f"/{name} has {size} characters (limit {MAX_CHARACTERS})")


@dataclass(frozen=True)
class GameCommands:
    key: str
    roots: Mapping[str, Root]
    cogs: tuple

    @classmethod
    def collect(cls, key: str, builder: Builder, cogs: tuple) -> GameCommands:
        roots = {root.name: root for root in builder.tree.get_commands()}
        return cls(key, MappingProxyType(roots), cogs)

    def check_sizes(self, tree) -> None:
        for root in self.roots.values():
            size = command_size(root.to_dict(tree))
            if size > MAX_CHARACTERS:
                raise CommandTooLarge(root.name, size)


class MergeNeeded(RuntimeError):
    def __init__(self, conflicts: dict[str, tuple[str, ...]]):
        self.conflicts = conflicts
        detail = ", ".join(f"/{name} ({', '.join(keys)})" for name, keys in conflicts.items())
        super().__init__(f"Commands need merging: {detail}")


class TooManyCommands(RuntimeError):
    """The combined set cannot be uploaded to one server."""


class ReservedName(ConfigurationError):
    """A game cannot replace the administration command."""


@dataclass(frozen=True)
class Projection:
    roots: tuple[Root, ...]
    owners: Mapping[str, str]
    included: tuple[str, ...]
    left_out: tuple[str, ...]
    payload: list[dict]


def project(client, keys: Iterable[str]) -> Projection:
    """Use only completed sets. Failed games may still have names on the server."""
    included, left_out = [], []
    owners: dict[str, list[str]] = {}
    for key in sorted(set(keys)):
        if not client.is_started(key):
            if key not in client.failed:
                raise ValueError(f"Game {key} is not enabled in this installation.")
            left_out.append(key)
            continue
        included.append(key)
        game = client.game_commands[key]
        for name in game.roots:
            owners.setdefault(name, []).append(game.key)

    names = sorted(owners)
    conflicts = {name: tuple(owners[name]) for name in names if len(owners[name]) > 1}
    if conflicts:
        raise MergeNeeded(conflicts)
    if len(owners) > MAX_ROOTS:
        raise TooManyCommands(f"Server has {len(owners)} commands (limit {MAX_ROOTS}).")
    unique = {name: owners[name][0] for name in names}
    roots = tuple(client.game_commands[key].roots[name] for name, key in unique.items())
    return Projection(roots, MappingProxyType(unique), tuple(included), tuple(left_out),
                      [root.to_dict(client.tree) for root in roots])


def admin_payload(client, keys):
    """A removed game is still a valid disable target on servers that used it."""
    root = client.admin_root.to_dict(client.tree)
    disable = next(sub for sub in root["options"] if sub["name"] == "disable")
    choices = disable["options"][0]["choices"]
    for key in sorted(set(keys) - client.started.keys() - client.failed.keys()):
        choices.insert(0, {"name": key, "value": key})
        # Leave a way to clear even an installation at the choice or size cap.
        while len(choices) > 25 or command_size(root) > MAX_CHARACTERS:
            choices.pop()
    return root, {choice["value"] for choice in choices}


def guild_set(client, keys):
    """The same projection checks a proposed enablement and supplies the upload."""
    admin, _ = admin_payload(client, keys)
    current = project(client, (k for k in keys if k in client.started or k in client.failed))
    payload = [admin, *current.payload]
    owners = dict(current.owners, bot="bot")
    conflicts = {}
    for key in current.left_out:
        for root in client.known_roots.get(key, ()):
            name = root["name"]
            if name in owners:
                conflicts[name] = (*conflicts.get(name, (owners[name],)), key)
                continue
            owners[name] = key
            payload.append(root)
    if conflicts:
        raise MergeNeeded(conflicts)
    if len(payload) > MAX_ROOTS:
        raise TooManyCommands(f"Server has {len(payload)} commands (limit {MAX_ROOTS}).")
    return sorted(payload, key=lambda root: root["name"]), owners, current.included
