"""Data a launcher supplies before loading settings or commands."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib import import_module
from os import listdir, path as paths


_SHEETS = ("value_list", "sheet_forms", "read_values", "creation_state", "start_sheet",
           "finish_sheet", "copy_sheet", "forget_sheet", "sheet_view", "restore_screen",
           "name_of", "make_change", "tell")
_CONTRACTS = (*_SHEETS, "sheet_storage", "rules_in_force", "suggest_subjects",
              "resolve_subject", "announced_changes", "check_options", "start_test",
              "read_result", "show_result", "offers_for", "answer", "event_scope")


def is_engine_schema(folder: str) -> bool:
    engine = paths.dirname(__file__)
    path = paths.join(paths.dirname(engine), folder)
    return paths.normcase(paths.realpath(path)) == paths.normcase(paths.realpath(paths.join(engine, "schema")))


def check_migration(name: str, engine: bool):
    digits, separator, _ = name.partition("_")
    if not (separator and digits.isdecimal() and name.endswith((".sql", ".py"))):
        return
    if len(digits) != 3 or not digits.isascii():
        raise RuntimeError(f"Invalid migration {name}. Expected a three-digit version.")
    if digits == "000" or engine != ("002" <= digits <= "099"):
        allowed = "002-099" if engine else "001 or 100-999"
        raise RuntimeError(f"Invalid migration {name}. Expected version {allowed}.")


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
    posted: str | None = None  # (view, message) after sending controls
    has_open_question: str | None = None  # (view) -> preserve its buttons
    quick_answer: bool = False  # Subject and optional value only, using default options.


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
class Facilities:
    questions: bool
    outbox: bool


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
    sheet_lines: str | None = None  # (connection, rows, *, late, asked, standalone) -> (text, ids) pairs
    mark_changes: str | None = None  # (path, ids, delivery, late, attack)
    loggers: str | None = None  # module name -> logger name
    # Signatures and data for these callbacks live in engine.table.contracts.
    value_list: str | None = None
    sheet_storage: str | None = None
    sheet_forms: str | None = None
    read_values: str | None = None
    creation_state: str | None = None
    start_sheet: str | None = None
    finish_sheet: str | None = None
    copy_sheet: str | None = None
    forget_sheet: str | None = None
    sheet_view: str | None = None
    restore_screen: str | None = None
    name_of: str | None = None
    rules_in_force: str | None = None
    suggest_subjects: str | None = None
    resolve_subject: str | None = None
    make_change: str | None = None
    tell: str | None = None
    announced_changes: str | None = None
    check_options: str | None = None
    start_test: str | None = None
    read_result: str | None = None
    show_result: str | None = None
    offers_for: str | None = None
    answer: str | None = None
    event_scope: str | None = None

    @property
    def uses_journal(self) -> bool:
        return not self.first_install and any(map(is_engine_schema, self.schema.folders))

    @property
    def facilities(self) -> Facilities:
        return Facilities(
            questions=bool(self.commands.posted or self.commands.has_open_question),
            outbox=bool(self.sheet_lines and self.mark_changes),
        )

    def targets(self):
        """Yield field paths and references in startup order, without importing anything."""
        commands = self.commands
        for path, value in (
            ("texts.entries", self.texts.entries), ("texts.defaults", self.texts.defaults),
            ("texts.names", self.texts.names), ("dice_terms", self.dice_terms),
            ("schema.functions", self.schema.functions), ("load_content", self.load_content),
            ("issue_link", self.issue_link), ("commands.groups", commands.groups),
            ("commands.free", commands.free), ("commands.dead_press", commands.dead_press),
            ("commands.after_ready", commands.after_ready), ("commands.posted", commands.posted),
            ("commands.has_open_question", commands.has_open_question),
            ("sheet_lines", self.sheet_lines), ("mark_changes", self.mark_changes), ("loggers", self.loggers),
        ):
            if isinstance(value, str) and path in ("schema.functions", "commands.groups", "commands.free",
                                                   "commands.after_ready"):
                raise SystemExit(f"{self.title} field {path} = {value!r} must be a tuple of names.")
            if isinstance(value, (tuple, list)):
                for index, name in enumerate(value):
                    yield f"{path}[{index}]", name
            elif value is not None:
                yield path, value
        for path in _CONTRACTS:
            name = getattr(self, path)
            if name is not None:
                if not isinstance(name, str):
                    raise SystemExit(f"{self.title} field {path} = {name!r} must be a name.")
                yield path, name

    def resolve_target(self, path: str, name: str):
        """Report the same field for early text and logger loads as for pre-login checks."""
        source = f"{self.title} field {path} = {name!r}"
        try:
            target = resolve(name)
        except Exception as exc:
            cause = " ".join(str(exc).split())
            raise SystemExit(f"{source} could not be resolved ({type(exc).__name__}: {cause}).") from None
        if path in ("texts.entries", "texts.defaults", "loggers"):
            if not isinstance(target, Mapping):
                raise SystemExit(f"{source} must name a mapping.")
        elif not callable(target):
            raise SystemExit(f"{source} must name a callable.")
        return target

    def logger_name(self, module: str) -> str:
        if self.loggers is None:
            return module
        return self.resolve_target("loggers", self.loggers).get(module, module)

    def _check_schema(self):
        shared = tuple(map(is_engine_schema, self.schema.folders))
        if sum(shared) > 1:
            raise SystemExit(f"{self.title} field schema.folders repeats the engine schema.")
        if not any(shared):
            for field_name in _CONTRACTS:
                if getattr(self, field_name) is not None:
                    raise SystemExit(f"{self.title} field {field_name} requires engine/schema in schema.folders.")
        else:
            required = _SHEETS if self.commands.groups or self.commands.free else ()
            for field_name in ("rules_in_force", *required):
                if not getattr(self, field_name):
                    raise SystemExit(f"{self.title} needs field {field_name} for the journal.")
        root = paths.dirname(paths.dirname(__file__))
        for folder, engine in zip(self.schema.folders, shared):
            try:
                for name in sorted(listdir(paths.join(root, folder))):
                    check_migration(name, engine)
            except (OSError, RuntimeError) as exc:
                raise SystemExit(f"{self.title} field schema.folders: {exc}") from None

    def resolve_startup(self) -> None:
        """Fail before login if any part of the selected installation is missing."""
        if not self.first_install:
            self._check_schema()
        if (self.sheet_lines is None) != (self.mark_changes is None):
            raise SystemExit(f"{self.title} needs both sheet_lines = {self.sheet_lines!r} "
                             f"and mark_changes = {self.mark_changes!r} for sheet delivery.")
        for path, name in self.targets():
            self.resolve_target(path, name)

    @property
    def variant_env(self) -> str:
        return self.env_prefix + "DEFAULT_RULESET"
