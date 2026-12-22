"""Data a launcher supplies before loading settings or commands."""
from __future__ import annotations

from dataclasses import dataclass, field
from importlib import import_module


def resolve(name: str):
    """Load one module:thing at its point of use."""
    module, attr = name.split(":")
    return getattr(import_module(module), attr)


@dataclass(frozen=True)
class Schema:
    folders: tuple[str, ...]
    functions: tuple[str, ...] = ()  # installers called with (connection, path)


@dataclass(frozen=True)
class Commands:
    groups: tuple[str, ...]  # cog classes
    free: tuple[str, ...]    # register(bot)
    dead_press: str | None = None
    after_ready: tuple[str, ...] = ()  # async callbacks taking the bot


@dataclass(frozen=True)
class Texts:
    languages: dict[str, str]  # in catalogue column order, default first
    entries: str
    locale_prefixes: dict[str, str] = field(default_factory=dict)  # first matching prefix wins
    names: str | None = None  # (connection) -> language -> key -> display name
    name_params: set[str] = field(default_factory=set)
    variant_params: dict[str, tuple[str, ...]] = field(default_factory=dict)
    defaults: str | None = None
    replaces: dict[str, tuple[str, ...]] = field(default_factory=dict)
    singular: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Game:
    key: str
    title: str
    env_prefix: str
    env_file: str
    data_dir: str
    db_default: str
    first_migration: str
    variants: dict[str, str]  # stored key -> text code
    default_variant: str
    roles: dict[str, str]
    schema: Schema
    load_content: str | None
    commands: Commands
    texts: Texts
    adjust_digits: int
    dice_terms: str | None = None  # (character or None) -> word -> expression.NamedTerm
    variant_aliases: dict[str, str] = field(default_factory=dict)
    issues_url: str = ""
    issue_link: str | None = None
    first_install: bool = False

    def resolve_startup(self) -> None:
        """Fail before login if any part of the selected installation is missing."""
        commands = self.commands
        for name in (self.texts.entries, self.texts.defaults, self.texts.names, self.dice_terms,
                     *self.schema.functions,
                     self.load_content, self.issue_link, *commands.groups, *commands.free,
                     commands.dead_press, *commands.after_ready):
            if name is not None:
                resolve(name)

    @property
    def variant_env(self) -> str:
        return self.env_prefix + "DEFAULT_RULESET"
