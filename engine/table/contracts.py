"""Typed entry points for the selected game's optional sheet and subject functions."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from sqlite3 import Connection
from typing import Literal

from engine.launch import current
from engine.storage.one_tx import Shared
from engine.table.records import Action, Call, Made, Need, Outcome, Place, Rules, Scalar, Subject, Viewer

Reader = Connection | Shared
Operation = Literal["set", "add", "subtract", "clear"]
Purpose = Literal["check", "change"]


@dataclass(frozen=True)
class Definition:
    key: str
    kind: Literal["counter", "stat", "skill", "derived", "text"]
    many: bool = False
    entry: Literal["plain", "signed"] = "plain"
    dice_word: str | None = None


@dataclass(frozen=True)
class Storage:
    table: str
    owner_column: str
    watched: tuple[str, ...]
    copied: bool
    new_ids: bool


@dataclass(frozen=True)
class FormField:
    key: str
    what_blank_does: str
    row: int | None = None


@dataclass(frozen=True)
class Form:
    key: str
    when: str
    fields: tuple[FormField, ...]

    def __post_init__(self):
        if len(self.fields) > 5:
            raise ValueError("Too many fields in form " + self.key)


@dataclass(frozen=True)
class Blank:
    value: Scalar
    text: str


@dataclass(frozen=True)
class Bounds:
    low: int | None = None
    high: int | None = None


@dataclass(frozen=True)
class Value:
    key: str
    now: Scalar
    stored: Scalar
    version: int
    row: int | None = None
    blank: Blank | None = None
    parts: dict[str, Scalar] = field(default_factory=dict)
    limit: int | None = None
    floor: int | None = None
    ops: dict[Operation, Bounds] = field(default_factory=dict)


@dataclass(frozen=True)
class Values:
    revision: int
    items: tuple[Value, ...]


@dataclass(frozen=True)
class Creation:
    done: tuple[str, ...]
    next: str | None
    errors: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    need: Need | None = None


@dataclass(frozen=True)
class Page:
    title: str
    fields: tuple[tuple[str, str], ...]
    lines: tuple[str, ...]
    footer: str
    pages: tuple[str, ...]


@dataclass(frozen=True)
class Screen:
    key: str
    state: dict[str, object]


@dataclass(frozen=True)
class Suggestion:
    key: str
    label: str
    shown: Scalar


@dataclass(frozen=True)
class Edit:
    key: str
    op: Operation
    value: Scalar
    row: int | None = None


@dataclass(frozen=True)
class Change:
    kind: str
    target: int
    fields: tuple[Edit, ...]
    reason: str
    data: dict[str, object] = field(default_factory=dict)

    def action(self) -> Action:
        """Bind every edit, including the row and blank input, to a confirmation."""
        return Action(self.kind, self.target, data=asdict(self))


def _function(field_name: str):
    game = current()
    name = getattr(game, field_name)
    if name is None:
        raise RuntimeError(f"{game.title} has no {field_name} contract")
    return game.resolve_target(field_name, name)


def value_list() -> tuple[Definition, ...]:
    """List the game's permanent value keys and their input formats."""
    return _function("value_list")()


def sheet_storage() -> tuple[Storage, ...]:
    """Describe ownership, change tracking and copy policy by table."""
    return _function("sheet_storage")()


def sheet_forms() -> tuple[Form, ...]:
    """List groups of editable fields and their availability."""
    return _function("sheet_forms")()


def read_values(tx: Reader, character: int, keys: tuple[str, ...] | None, viewer: Viewer,
                place: Place, purpose: Literal["show", "edit", "rule"]) -> Values:
    """Read selected keys (None selects all), retaining blanks, row numbers and revision."""
    revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (character,)).fetchone()
    values = _function("read_values")(tx, character, keys, viewer, place, purpose)
    if (not isinstance(values, Values) or type(values.revision) is not int or values.revision != revision
            or not isinstance(values.items, tuple) or not all(isinstance(item, Value) for item in values.items)):
        raise ValueError("read_values must return Values with the current character revision")
    return replace(values, revision=revision)


def creation_state(tx: Reader, character: int) -> Creation:
    """Inspect a draft for remaining work and any decision needed at completion."""
    return _function("creation_state")(tx, character)


def allocate(tx: Shared, actor: str, name: str, variant: str, limit: int) -> int | None:
    count, = tx.execute("SELECT count(*) FROM characters WHERE owner=?", (actor,)).fetchone()
    if count >= limit:
        return None
    return tx.execute("INSERT INTO characters(owner, name, variant) VALUES (?, ?, ?)",
                      (actor, name, variant)).lastrowid


def start_sheet(call: Call, name: str, variant: str, *, limit: int) -> Outcome:
    """Allocate a character, run the initializer and return its number on success."""
    journal = call.journal.start(name, variant, limit)
    if journal is None:
        return Outcome("refused", why="collection_full")
    target = replace(call, action=journal.request.action, journal=journal)
    result = _function("start_sheet")(target, name, variant)
    return replace(result, made=Made(target.character)) if result.status == "done" else result


def finish_sheet(call: Call) -> Outcome:
    """Ask the game to validate and complete the current draft."""
    return _function("finish_sheet")(call)


def copy_sheet(call: Call, name: str, *, limit: int) -> Outcome:
    """Allocate a copy and preserve the game's per-collection old-to-new row maps."""
    source = call.character
    variant, = call.tx.execute("SELECT variant FROM characters WHERE character_id=?", (source,)).fetchone()
    new = allocate(call.tx, call.actor, name, variant, limit)
    if new is None:
        return Outcome("refused", why="collection_full")
    result = _function("copy_sheet")(call, source, new)
    if result.status != "done":
        return result
    for mapping in result.made.rows.values():
        if mapping.keys() & set(mapping.values()) or len(set(mapping.values())) != len(mapping):
            raise ValueError("Copy needs distinct fresh row numbers")
    return replace(result, made=replace(result.made, character=new))


def forget_sheet(call: Call) -> Outcome:
    """Run game cleanup first and remove just the character on success."""
    result = _function("forget_sheet")(call, call.character)
    if result.status == "done":
        call.tx.execute("DELETE FROM characters WHERE character_id=?", (call.character,))
    return result


def sheet_view(tx: Reader, character: int, page: str, viewer: Viewer, place: Place) -> Page:
    """Render one page with its navigation choices."""
    return _function("sheet_view")(tx, character, page, viewer, place)


def restore_screen(tx: Reader, key: str, hint: str, viewer: Viewer, place: Place) -> Screen | None:
    """Look up a screen from a navigation hint, returning None when unavailable."""
    return _function("restore_screen")(tx, key, hint, viewer, place)


def name_of(tx: Reader, kind: str, key: str, owner: int | None, viewer: Viewer, place: Place) -> str | None:
    """Return an allowed display name or None for the caller's generic fallback."""
    return _function("name_of")(tx, kind, key, owner, viewer, place)


def rules_in_force(tx: Reader, campaign: int | None, character: int | None) -> Rules:
    """Load the applicable settings with their version number."""
    return _function("rules_in_force")(tx, campaign, character)


def suggest_subjects(tx: Reader, text: str, viewer: Viewer, place: Place, character: int | None,
                     rules: Rules, purpose: Purpose) -> tuple[Suggestion, ...]:
    """Find up to 25 visible completions for a partial subject."""
    return _function("suggest_subjects")(tx, text, viewer, place, character, rules, purpose)[:25]


def resolve_subject(call: Call, text: str, character: int | None, number: int | None,
                    purpose: Purpose) -> Subject | Outcome:
    """Resolve a subject inside the write, returning its details or a refusal."""
    return _function("resolve_subject")(call, text, character, number, purpose)


def make_change(call: Call, change: Change) -> Outcome:
    """Apply the requested edits together and return the game's decision."""
    if change.action() != call.action:
        raise ValueError("Edits differ from authorized action")
    return _function("make_change")(call, change)


def tell(tx: Reader, result: tuple[int, ...] | Outcome, viewer: Viewer, place: Place) -> tuple[str, ...]:
    """Turn event numbers or an outcome into lines for one audience."""
    return _function("tell")(tx, result, viewer, place)


def announced_changes(tx: Reader, event: int, before: Values, after: Values,
                      viewer: Viewer, place: Place) -> tuple[str, ...] | None:
    """Select announcement lines for one event when sheet delivery is enabled."""
    if not current().facilities.outbox:
        return None
    return _function("announced_changes")(tx, event, before, after, viewer, place)
