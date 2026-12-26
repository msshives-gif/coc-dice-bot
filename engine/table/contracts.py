"""Typed entry points for the selected game's optional sheet and subject functions."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from sqlite3 import Connection
from types import MappingProxyType
from typing import Literal

from engine.launch import current
from engine.storage import builds
from engine.storage.one_tx import Shared
from engine.table import audience
from engine.table.editor import Editor, EditorButton, Form, FormField
from engine.table.ticks import Many
from engine.table.records import (
    About, Action, Answer, Call, Comparison, Contest, Display, Made, Need, Offer, Option,
    Options, Outcome, Place, Position, Request, Result, Rules, Scalar, Subject, Test, Viewer,
)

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
    placeholder: str = ""  # an example specific to this row when editing


@dataclass(frozen=True)
class Values:
    revision: int
    items: tuple[Value, ...]
    edit_notice: str = ""  # above the first input when editing these values


@dataclass(frozen=True)
class Creation:
    done: tuple[str, ...]
    next: str | None
    errors: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    need: Need | None = None
    # The forms this record takes, when it is another kind of record than the game's sheet (a combatant card has
    # no characteristics to edit): only these are offered, and a page offers Edit only if one of them is not a
    # section's. None: every form its phase allows.
    forms: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Row:
    """One entry in a section. The number is the game's stable row number."""
    id: int
    label: str
    line: str = ""
    actions: tuple[tuple[str, str], ...] = ()  # (change kind, button label) offered while it is selected
    detail: tuple[str, ...] = ()  # more lines, shown while it is selected
    brief: str = ""  # the row's description in the select, when it should differ from its line
    # Actions, "remove" or row links shown but not pressable right now. Display only: a press that still
    # arrives (a copy drawn before, after a restart) reaches the game, whose own check answers it.
    greyed: tuple[str, ...] = ()


@dataclass(frozen=True)
class Section:
    """A list of rows on a page. Add opens the form unbound; Edit opens it bound to the selected row.

    The game names its Add and Remove buttons; an empty label leaves the button out.
    The page and section keys find the screen again after a restart, so keep them stable.
    Remove and the row's actions submit Change(kind, character, (), "", {"section": key, "row": id})
    against the sheet revision the screen showed.

    A section may also offer a list through the picker (`pick`, the list key the game's pick_list reads),
    more forms bound to the selected row (`edits`), and buttons of its own that need no row (`buttons`):
    "form:<key>" opens that form, anything else submits Change(kind, character, (), "", {"section": key}).
    Taking an entry from the picker submits Change("take", character, (), "", {"section": key,
    "list": pick, "entry": entry key}) against the revision the picker showed. While `full` is set,
    Add and the picker show disabled and the section says why. `greyed` names targets among `buttons` (and a
    row's `greyed` kinds among its actions) shown disabled right now; the game still answers a press that arrives.
    """
    key: str
    title: str
    rows: tuple[Row, ...]
    form: str | None = None
    empty: str = ""
    add: str = ""
    remove: str = ""
    pick: str = ""
    pick_label: str = ""
    edits: tuple[tuple[str, str], ...] = ()  # (form key, button label), each bound to the selected row
    buttons: tuple[tuple[str, str], ...] = ()  # ("form:<key>" or a change kind, button label)
    full: str = ""
    greyed: tuple[str, ...] = ()  # targets among buttons shown but not pressable right now
    # A card already summarized on the parent page. Number entries in display order, keeping IDs private.
    heading: str = ""
    blocked: str = ""  # why this owner cannot change the section here
    intro: str = ""
    footer: str = ""
    host: str = ""  # alternative to pick: a registered host handles the list and its return
    token: str = ""
    revision: int | None = None  # read with the rows, when token is set
    positional: bool = False  # a row number is valid only at the revision that supplied it
    links: tuple[tuple[str, str, bool], ...] = ()  # other owner screens (key, title, needs selection)
    editable: tuple[int, ...] | None = None  # only these rows have the bound form
    # Alternate picker hosts by opening screen ("editor" or a registered four-digit return marker).
    # Each host returns the picker to the same Place including its origin.
    hosts: tuple[tuple[str, str], ...] = ()
    defer_private: bool = False  # reserve a private response before a section write or its confirmation


@dataclass(frozen=True)
class Entry:
    """One entry the picker offers. The key comes back to the game on the card and on Take.

    `words`: more text a search finds it by and never shows (its names in other languages, other names).
    `disabled`: why it cannot be taken right now. The list shows the reason beside it and its card greys Take; a
    press that still arrives reaches the game, whose own check answers it."""
    key: str
    label: str
    line: str = ""
    category: str = ""
    words: str = ""
    disabled: str = ""
    mark: str = ""  # shown before the name in both the menu and the list


@dataclass(frozen=True)
class Picks:
    """A whole list. The picker searches it, filters it by category and pages it; the game orders it.

    `split`: characters that also separate words when searching, in what is typed and in what is searched (a
    game's names may join words with them). `hidden`: entries the list does not offer now, never shown; when a
    search finds nothing on the list but would find one of these, or a card's entry went to them, `hidden_note`
    says why. `many`: entries are ticked several at a time and saved together (engine/table/ticks.py)."""
    entries: tuple[Entry, ...]
    categories: tuple[tuple[str, str], ...] = ()  # (key, label), in the order to offer them
    title: str = ""
    note: str = ""
    split: str = ""
    hidden: tuple[Entry, ...] = ()
    hidden_note: str = ""
    many: Many | None = None


@dataclass(frozen=True)
class Card:
    """One entry's card, when it offers more than the shared Take (pick_card may return its lines alone).

    `actions` are its buttons in order, (kind, label); "take" is Take. An empty label takes the shared word. Each
    is sent like Take: from a section, Change(kind, character, (), "", {"section", "list", "entry"}) against the
    sheet revision the card showed; from a game's own screen, to that screen's take. `greyed` names kinds shown but
    not pressable right now (the game still answers a press that arrives), `danger` kinds drawn red."""
    lines: tuple[str, ...]
    actions: tuple[tuple[str, str], ...] = (("take", ""),)
    greyed: tuple[str, ...] = ()
    danger: tuple[str, ...] = ()
    # Section Take may open a form instead. Its first field starts with this editable value.
    form: tuple[str, str] | None = None


@dataclass(frozen=True)
class SheetEntry(Entry):
    """A sheet on the viewer's list. Its key is its decimal number. Without a card it opens directly."""
    card: Card | None = None
    toggle: str = ""
    toggle_disabled: bool = False
    revision: int | None = None
    token: str = ""


@dataclass(frozen=True)
class Tab:
    """A page named by a button of its own: the page's key in Page.pages, its label and an optional emoji."""
    key: str
    label: str
    emoji: str = ""


# The tones a page may take, by the sheet's state; any other draws in the plain colour.
TONES = ("draft", "ready", "archived")


@dataclass(frozen=True)
class Page:
    """One page of a sheet for one viewer. A page with a tone or an image is drawn as a card: its lines are the
    card's text and its fields the card's fields, fitted to Discord's sizes; when something had to be left out, the
    card ends with `more` (a field's name and text) saying where the rest is. `tabs`, one per key of `pages` in the
    same order, turn the pages by name instead of Previous and Next."""
    title: str
    fields: tuple[tuple[str, str], ...]
    lines: tuple[str, ...]
    footer: str
    pages: tuple[str, ...]
    sections: tuple[Section, ...] = ()
    tabs: tuple[Tab, ...] = ()
    tone: str = ""
    image: str = ""  # a picture's link, shown beside the card's text
    more: tuple[str, ...] = ()


# What a viewer may do with a sheet (engine/table/audience.py::sheet_access): its owner edits it; a GM of the
# campaign it plays in views it, read-only. Anyone else is refused before the game is asked for a page.
EDIT, VIEW = audience.EDIT, audience.VIEW


@dataclass(frozen=True)
class Viewing(Viewer):
    """The viewer of a sheet page and where they look from: the language to write in, the channel and server of the
    screen, what they may do (EDIT or VIEW: read-only unless said), for VIEW the campaign whose GM they are, and
    the place they read it in ("channel" for a post everyone sees, else "private"). The game draws the page that
    viewer may see there (a GM's page may show what the owner's does not, and the reverse)."""
    channel: object = None
    guild: object = None
    access: str = VIEW
    campaign: int | None = None
    place: str = "private"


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
    target: int | None  # a scoped group change has no single acting sheet
    fields: tuple[Edit, ...]
    reason: str
    data: dict[str, object] = field(default_factory=dict)

    def action(self) -> Action:
        """Bind every edit, including the row and blank input, to a confirmation."""
        return Action(self.kind, self.target, data=asdict(self))


@dataclass(frozen=True)
class EventPermit:
    """One event. A price requires a payment by this character for these changes."""
    kind: str
    character: int | None
    price: Mapping[str, int] | None = None
    adjusts: tuple[str, ...] = ()  # balances this event may change independently of charges

    def __post_init__(self):
        if self.price is not None:
            object.__setattr__(self, "price", MappingProxyType(dict(self.price)))


@dataclass(frozen=True)
class TestPermit:
    """One new version. A fresh reservation has no number yet, and may name its predecessor."""
    test: int | None = None
    version: int = 1
    replaces: int | None = None
    parent: int | None = None


@dataclass(frozen=True)
class EventScope:
    """The game checks the actor's rights. Each permit can be used once.

    The caller supplies a globally unique request ID (the interaction ID on Discord).
    The runner checks journal events for that request and the payers' balances.
    Every listed price protects its keys even if an optional event is omitted.
    An unpriced event needs an explicit adjustment grant to move a protected key.
    This catches mistakes in games using the journal API. Games and their triggers
    must never insert journal records directly.
    """
    authority: str
    required: tuple[EventPermit, ...]
    optional: tuple[EventPermit, ...] = ()
    characters: tuple[int, ...] = ()  # additional sheets affected outside the journal
    question: int | None = None
    versions: tuple[TestPermit, ...] = ()
    # Tests default to the acting owner. Event-only actions without an audience check their own rights.
    may: str | None = None

    # None leaves pricing to the offer. An empty tuple explicitly grants no payments.
    price: tuple | None = None
    check_set: Callable[[Reader, tuple[int, ...]], bool] | None = None
    record_campaign: bool = False  # also attribute each event, not just the scoped receipt

    def subjects(self, acting: int | None) -> tuple[int, ...]:
        targets = (p.character for p in self.required + self.optional)
        return tuple(dict.fromkeys(i for i in (acting, *self.characters, *targets) if i is not None))


def offer_channel(tx: Reader, original, channel, campaign) -> bool:
    """Where actions are allowed. History can have a wider reach than its controls."""
    if current().offer_channel is None:
        return original == channel
    return _read("offer_channel", tx, original, channel, campaign) is True


def action_sheets(reader, request, scope):
    acting = request.action.character
    ids = scope.subjects(acting) if scope else (() if acting is None else (acting,))
    return {i: read_values(reader, i, None, Viewer(request.actor, acting), "private", "rule")
            for i in ids}


def event_scope(tx: Reader, request: Request) -> EventScope | None:
    """Resolve permissions under the lock. None keeps normal journal authorization."""
    if current().event_scope is None:
        return None
    scope = _read("event_scope", tx, request)
    if scope is not None and (not isinstance(scope, EventScope) or not scope.authority):
        raise ValueError("Expected an event scope with authority")
    return scope


def _function(field_name: str):
    game = current()
    name = getattr(game, field_name)
    if name is None:
        raise RuntimeError(f"{game.title} has no {field_name} contract")
    return game.resolve_target(field_name, name)


def _read(name, tx, *args):
    """Isolate display helpers even when a game invokes them from its writer."""
    scope = getattr(tx, "_journal_reader", None)
    if scope is None:
        return _function(name)(tx, *args)
    with scope() as reader:
        return _function(name)(reader, *args)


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
                place: Place, purpose: Literal["show", "edit", "rule"], *, token: str = "") -> Values:
    """Read selected keys (None selects all), retaining blanks, row numbers and revision."""
    revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (character,)).fetchone()
    if token and keys is not None and token not in keys:
        keys = (*keys, token)
    values = _function("read_values")(tx, character, keys, viewer, place, purpose)
    if (not isinstance(values, Values) or type(values.revision) is not int or values.revision != revision
            or not isinstance(values.items, tuple) or not all(isinstance(item, Value) for item in values.items)):
        raise ValueError("read_values must return Values with the current character revision")
    return replace(values, revision=screen_revision(values, token))


def screen_revision(values: Values, token: str) -> int:
    """Exactly one integer dependency, also present when the journal reads all rule inputs."""
    if not token:
        return values.revision
    found = [v.now for v in values.items if v.key == token and v.row is None]
    if len(found) != 1 or type(found[0]) is not int:
        raise ValueError("Missing or ambiguous screen revision")
    return found[0]


def creation_state(tx: Reader, character: int) -> Creation:
    """Inspect a draft for remaining work and any decision needed at completion."""
    return _function("creation_state")(tx, character)


@dataclass(frozen=True)
class SheetWrite:
    """A game-owned transaction with no journal request, dice or receipt."""
    tx: Reader
    actor: str
    action: Action

    @property
    def character(self):
        return self.action.character


def made(variant: str) -> bool:
    """A record its maker answers for rather than a player (Game.made_variants)."""
    return variant in current().made_variants


def allocate(tx: Reader, actor: str, name: str, variant: str, limit: int | None) -> int | None:
    """Use None when the game limits a subset of the collection itself. Records a maker answers for are counted
    apart from sheets, each against the same limit."""
    if limit is not None:
        kinds = tuple(current().made_variants)
        if kinds:
            test = "IN" if made(variant) else "NOT IN"
            count, = tx.execute(f"SELECT count(*) FROM characters WHERE owner=? AND variant {test} "
                                f"({','.join('?' * len(kinds))})", (actor, *kinds)).fetchone()
        else:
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


def copy_sheet(call: Call | SheetWrite, name: str, *, limit: int | None) -> Outcome:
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


def forget_sheet(call: Call | SheetWrite) -> Outcome:
    """Run game cleanup first and remove just the character on success."""
    result = _function("forget_sheet")(call, call.character)
    if result.status == "done":
        builds.ending(call.tx, call.character)
        call.tx.execute("DELETE FROM characters WHERE character_id=?", (call.character,))
    return result


def sheet_view(tx: Reader, character: int, page: str, viewer: Viewer, place: Place) -> Page:
    """Render one page with its navigation choices."""
    return _read("sheet_view", tx, character, page, viewer, place)


def sheet_editor(tx: Reader, viewer: Viewing, index: int) -> Editor:
    return _read("sheet_editor", tx, viewer, index)


def editor_form(tx: Reader, viewer: Viewing, key: str, *, preview=False) -> Form | None:
    """Preview returns current fields without opening or replacing a pending question."""
    return _read("editor_form", tx, viewer, key, preview)


@dataclass(frozen=True)
class EditorSave:
    notices: tuple[str, ...] = ()
    changed: bool = True


def editor_save(tx: Shared, viewer: Viewing, form: Form, edits: tuple[Edit, ...]) -> EditorSave:
    """Save the fields together and distinguish a successful no-op from a change."""
    return _function("editor_save")(tx, viewer, form, edits)


def sheet_entries(tx: Reader, viewer: Viewing) -> Picks:
    """The owner's sheets and their cards, in the order and language for this channel."""
    return _read("sheet_entries", tx, viewer)


def delete_sheet(call: Call) -> Outcome:
    """A game with its own deletion rules asks first and runs its service only on confirmation."""
    result = _function("delete_sheet")(call)
    if call.confirmed is None and result.status not in ("needs", "refused"):
        raise ValueError("Deletion requires confirmation")
    return result


def restore_screen(tx: Reader, key: str, hint: str, viewer: Viewer, place: Place) -> Screen | None:
    """Look up a screen from a navigation hint, returning None when unavailable."""
    return _read("restore_screen", tx, key, hint, viewer, place)


def name_of(tx: Reader, kind: str, key: str, owner: int | None, viewer: Viewer, place: Place) -> str | None:
    """Return an allowed display name or None for the caller's generic fallback."""
    return _read("name_of", tx, kind, key, owner, viewer, place)


def pick_list(tx: Reader, key: str, character: int, viewer: Viewer) -> Picks:
    """The entries of one list for this character, in the order to show them."""
    return _read("pick_list", tx, key, character, viewer)


def pick_card(tx: Reader, key: str, entry: str, character: int, viewer: Viewer) -> tuple[str, ...] | Card | None:
    """The lines of one entry's card (or a Card with its own buttons), or None when the list no longer holds it."""
    return _read("pick_card", tx, key, entry, character, viewer)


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
    return _read("tell", tx, result, viewer, place)


def announced_changes(tx: Reader, event: int, before: Values, after: Values,
                      viewer: Viewer, place: Place) -> tuple[str, ...] | None:
    """Select announcement lines for one event when sheet delivery is enabled."""
    if not current().facilities.outbox:
        return None
    return _read("announced_changes", tx, event, before, after, viewer, place)


def check_options(tx: Reader | None = None, character: int | None = None) -> tuple[Option, ...]:
    """Describe command inputs. Forms match displayed labels and choices
    literally, ignoring case. The longest matching label or choice wins.
    With a character (and a reader), the options may be that character's own:
    its weapons, the ammunition it has loaded. Without one, the options a command
    signature is built from.
    """
    return _function("check_options")(tx, character)


def touches(tx: Reader, request: Request) -> tuple[int, ...]:
    """Other records this action may change besides its own character, under the lock: one change across two
    records (an attack lowers the attacker's magazine and raises the target's wounds) in one write, one receipt and
    one event. The game decides who may; the runner checks that each record it names changed only with a line
    naming it (engine/table/journal.py::Line). A game without the callback touches nothing else."""
    if current().touches is None:
        return ()
    found = _read("touches", tx, request)
    if not isinstance(found, tuple) or not all(type(i) is int for i in found):
        raise ValueError("touches must return a tuple of character numbers")
    return tuple(dict.fromkeys(i for i in found if i != request.action.character))


def answer_with(call: Call, contest: int, kind: str) -> Outcome:
    """Answer a contest with one of the kinds of answer the game offered on it (an offer keyed "answer:<kind>"): a
    test on a subject the game names, a test it reads against the first without comparing, or a plain choice with
    no test. The game writes the answering side (exactly one test, a reading without dice for a plain choice) and
    answers the contest; the engine shows the kinds and records the choice, never interpreting it. The engine's
    own kind ``unanswered`` comes from the starter once a contest that names its answerer has expired."""
    return _function("answer_with")(call, contest, kind)


def start_test(call: Call, subject: Subject, options: Options,
               contest: int | Literal["open", "named"] | None, replaces: int | None) -> Outcome:
    """Write a test or answer an invitation. Reroll a side with a new reading.

    Transferring a contest to a replacement awaits a game that needs it."""
    return _function("start_test")(call, subject, options, contest, replaces)


def may_change(test, how):
    """Ask the game under the lock, before debiting or throwing."""
    return _function("may_change")(test, how)


def read_result(tx: Reader, record: Test | Contest, now: int,
                sides: tuple[Result | None, Result | None]) -> Result | Comparison:
    """Interpret one history, or compare previously evaluated sides without recursion."""
    return _read("read_result", tx, record, now, sides)


def show_result(tx: Reader, position: Position, viewer: Viewer, place: Place,
                size: Literal["post", "line", "full"]) -> Display:
    """Format the evaluated histories at position.now with a numbered footer."""
    return _read("show_result", tx, position, viewer, place, size)


def offers_for(tx: Reader, position: Position, viewer: Viewer, place: Place, now: int) -> tuple[Offer, ...]:
    """Quote decisions with unique keys per record, one per kind of point.

    Each quote includes its price, dependencies, right and deadline.
    Set unavailable to a private refusal to omit an unaffordable choice
    and explain a press on an earlier button with the same terms.
    The answer key only opens an invitation. Leave its price empty and
    confirm false and choice unset. start_test sets the terms for the new side.
    """
    return _read("offers_for", tx, position, viewer, place, now)


def answer(call: Call, about: About, key: str, typed: Answer) -> Outcome:
    """Apply a freshly authorized offer and return the resulting journal outcome."""
    return _function("answer")(call, about, key, typed)


# /report (engine/discord/report.py, engine/game.py::Reports): the game stores the ticket in its own database.
@dataclass(frozen=True)
class Ticket:
    """What a person reported and where. ``number`` is the optional number they named (a roll), unchecked."""
    user: str
    guild: str | None
    channel: str | None
    language: str
    text: str
    version: str
    number: int | None = None


@dataclass(frozen=True)
class Filed:
    """The saved ticket. ``notes`` follow the receipt, already in the person's language. ``variant`` and ``place``
    (a text key) go into the optional issue form beside the person's text, the bot's version and the language."""
    number: int
    variant: str
    place: str
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Share:
    """The file the person may share: safe text only. ``gm``: it holds what players haven't seen."""
    text: str
    gm: bool = False
