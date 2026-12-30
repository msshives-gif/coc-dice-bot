"""Values shared by writers, readers and the caller that will display the result."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from engine.storage.one_tx import Shared

if TYPE_CHECKING:
    from engine.table.journal import Dependency, Journal


Place = Literal["channel", "private", "refusal"]
Authority = Literal["owner", "anyone"]
Scalar = str | int | None
Price = tuple[dict[str, int], ...]
Dice = Callable[[int, int], list[int]]


def in_time(now: int, until: int | None) -> bool:
    """Both times are whole UTC epoch seconds. The final second counts."""
    return until is None or now <= until


@dataclass(frozen=True)
class Viewer:
    user: str
    character: int | None = None
    # The viewer's language for sheets and lists. Empty uses the game's default.
    lang: str = ""


@dataclass(frozen=True)
class Rules:
    values: Mapping[str, object]
    version: int


@dataclass(frozen=True)
class Version:
    kind: str
    id: int
    version: int


@dataclass(frozen=True)
class Choice:
    """An answer to one declared field. Dice are identified by the game's stable numbers."""
    key: str
    value: int | tuple[int, ...]


def number_choice(value: int | None) -> Choice | None:
    return None if value is None else Choice("number", value)


def whole(value) -> bool:
    return type(value) is int and -(2**63) <= value < 2**63


@dataclass(frozen=True)
class ChoiceSpec:
    """A number (unrestricted if values is empty) or a nonempty subset of the listed dice."""
    key: str
    kind: Literal["number", "dice"]
    values: tuple[int, ...] = ()

    def __post_init__(self):
        if (not isinstance(self.key, str) or not self.key or self.kind not in ("number", "dice")
                or not isinstance(self.values, tuple) or not all(map(whole, self.values))
                or len(set(self.values)) != len(self.values) or (self.kind == "dice" and not self.values)):
            raise ValueError("Invalid choice declaration")

    def accepts(self, choice: Choice | None) -> bool:
        if not isinstance(choice, Choice) or choice.key != self.key:
            return False
        value = choice.value
        if self.kind == "number":
            # The game explains its range. Journal.reading enforces the storage bound.
            return type(value) is int and (not self.values or value in self.values)
        return (isinstance(value, tuple) and bool(value) and all(map(whole, value))
                and len(set(value)) == len(value) and set(value) <= set(self.values))


NUMBER = ChoiceSpec("number", "number")


@dataclass(frozen=True)
class LineForm:
    title: str
    field: str
    placeholder: str
    maximum: int


@dataclass(frozen=True)
class Menu:
    """Keys of quoted choices on the same post. Each keeps its own price and deadline."""
    keys: tuple[str, ...]

    def __post_init__(self):
        if not self.keys or len(set(self.keys)) != len(self.keys):
            raise ValueError("Expected distinct menu choices")


@dataclass(frozen=True)
class Offer:
    price: Price
    until: int | None
    reads: tuple[Version, ...]
    key: str = ""
    label: str = ""
    # "named": a follow-up for the person a record belongs to (``sheet``), who need not be the roller: it writes
    # on that record alone (engine/table/authority.py::follow_up). Shown to everyone on the post.
    may: str = "owner"  # audience.py; "roller" is the stored spelling of "actor" on older buttons
    confirm: bool = False
    choice: ChoiceSpec | None = None
    unavailable: str | None = None
    sheet: int | None = None

    style: str = "secondary"
    emoji: str | None = None
    row: int | None = None
    opens: LineForm | Menu | None = None
    # A host can bind stable subject keys instead of translated captions. Earlier, wider
    # selections may still be honoured when the writer explains each excluded subject.
    subjects: tuple[str, ...] | None = None
    wider: tuple[tuple[str, ...], ...] = ()
    show_unavailable: bool = False  # keep this control greyed in its usual position

    @property
    def immediate(self) -> bool:
        return self.key != "answer" and not self.confirm and self.choice is None and self.opens is None


@dataclass(frozen=True)
class Expect:
    @classmethod
    def sheet(cls, character, revision, token=""):
        """A screen may watch a named value instead of the whole character revision."""
        if type(revision) is not int:
            raise ValueError("Missing sheet revision")
        return cls(values={token: revision}) if token else cls((Version("sheet", character, revision),))

    versions: tuple[Version, ...] = ()
    values: dict[str, Scalar] = field(default_factory=dict)
    until: int | None = None


@dataclass(frozen=True)
class Action:
    kind: str
    character: int | None = None
    test: int | None = None
    offer: str = ""
    number: int | None = None
    typed_name: str | None = None
    data: dict[str, object] = field(default_factory=dict)
    # "open": the test opens a contest; "named": it may open one that names its answerer, or settle at once (an
    # attack on a target that cannot answer); a number: it answers that contest.
    contest: int | Literal["open", "named"] | None = None
    choice: Choice | None = None


@dataclass(frozen=True)
class Request:
    request: str
    actor: str
    channel: str
    action: Action
    expect: Expect = field(default_factory=Expect)
    campaign: int | None = None
    in_place: bool = field(default=False, kw_only=True)  # resolve from the acting sheet under the write lock

    @property
    def authority(self) -> Authority:
        return "owner" if self.action.character is not None else "anyone"


@dataclass(frozen=True)
class Subject:
    kind: str
    key: str
    label: str
    value: int | None
    parts: dict[str, Scalar]
    rollable: Literal["yes", "ask"] = "yes"
    restriction: str | None = None


@dataclass(frozen=True)
class Need:
    reasons: tuple[str, ...]
    text: str
    shown: dict[str, Scalar]
    price: Price = ()
    subject: Subject | None = None
    kind: Literal["confirm"] = "confirm"


@dataclass(frozen=True)
class Confirmation:
    action: Action
    actor: str
    channel: str
    campaign: int | None
    revision: int | None
    rules_version: int
    expect: Expect
    need: Need
    until: int
    prompt: int


@dataclass(frozen=True)
class Made:
    character: int | None = None
    # Stable row numbers are local to each collection.
    rows: dict[str, dict[int, int]] = field(default_factory=dict)


@dataclass(frozen=True)
class Say:
    text: str
    audience: str


Source = Literal["thrown", "chosen", "same", "derived"]
Side = Literal["first", "second"]
ContestState = Literal["open", "answered", "expired", "unknown"]
Options = dict[str, Scalar]


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    kind: str
    default: Scalar
    choices: tuple[Scalar, ...] = ()
    range: tuple[int, int] | None = None
    conflicts: tuple[str, ...] = ()

    def accepts(self, value: Scalar) -> bool:
        if value is None:
            return self.default is None
        if self.kind == "toggle":
            return type(value) is bool
        if self.kind == "number":
            return type(value) is int and (self.range is None or self.range[0] <= value <= self.range[1])
        if self.kind == "text":
            return isinstance(value, str)
        return value in self.choices

    def conflict(self, values: Options) -> str | None:
        if values[self.key]:
            return next((key for key in self.conflicts if values[key]), None)


def option_values(specs: Mapping[str, Option], supplied: Options) -> Options | None:
    """Apply defaults and check names and switches. Games check other values in refusal order."""
    if supplied.keys() - specs.keys():
        return None
    values = {key: item.default for key, item in specs.items()} | supplied
    if any(item.kind == "toggle" and not item.accepts(values[key]) for key, item in specs.items()):
        return None
    return values


@dataclass(frozen=True)
class About:
    kind: Literal["test", "contest"]
    id: int


@dataclass(frozen=True)
class Contest:
    id: int
    version: int
    state: ContestState
    first: int
    second: int | None
    starter: str
    channel: str
    may: str
    until: int
    first_post: str | None
    second_post: str | None


@dataclass(frozen=True)
class Throw:
    sides: int
    faces: tuple[int, ...]


@dataclass(frozen=True)
class ReportReading:
    """Only displayed faces and a public or viewer-visible verdict. No user-supplied strings."""
    dice: tuple[Throw, ...] = ()
    verdict: bool | str | None = None
    symbols: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entry:
    version: int
    kind: Literal["reading", "adjust"]
    record: object
    source: Source | None
    rereads: int | None
    throws: tuple[Throw, ...]
    created_at: int | str
    chosen: int | None


@dataclass(frozen=True)
class Test:
    id: int
    roller: str
    character: int | None
    typed_name: str | None
    subject: str
    label: str
    channel: str
    rules_version: int
    replaces: int | None
    contest: int | None
    last_roll_or_choice_at: int
    created_at: int | str
    visibility: Literal["public", "private", "concealed", "sealed"]
    campaign: int | None
    history: tuple[Entry, ...]
    shown_id: str | None = None

    @property
    def shown(self) -> str:
        return self.shown_id or str(self.id)

    @property
    def version(self) -> int:
        return self.history[-1].version


@dataclass(frozen=True)
class Result:
    test: int
    version: int | None
    passed: bool | Literal["waiting"]
    word: str
    counts_as_failed: bool
    closed: tuple[Dependency, ...]
    detail: object


@dataclass(frozen=True)
class Comparison:
    contest: int
    state: ContestState
    version: int | None
    until: int | None
    sides: tuple[Result | None, Result | None]
    promised: tuple[Side, ...]
    winner: Side | Literal["gm"] | None
    by: str | None
    margin: int | None


@dataclass(frozen=True)
class Verdict(Comparison):
    """A game judges by its own categories. Each side keeps its own failure status."""
    detail: object


@dataclass(frozen=True)
class Position:
    """A single evaluation, including the facts needed to quote a change."""
    about: About
    result: Result | Comparison
    test: Test | None
    contest: Contest | None
    comparison: Comparison | None
    reads: tuple[Version, ...]
    last_roll_or_choice_at: int | None
    histories: tuple[Test, ...]
    now: int
    post: int | None = None  # the test whose post or private copy is being drawn, when a screen draws one


@dataclass(frozen=True)
class Section:
    """A part of a card under the description, in order: a heading over its lines (no heading: the lines alone),
    then its fields side by side. A result with more than one axis gives each axis a section, worded by the game."""
    heading: str = ""
    lines: tuple[str, ...] = ()
    fields: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Footer:
    """The footer's parts, as the game words them: who acted and the context (a campaign, its rules).
    The engine adds the roll's number in the shared wording and joins the parts."""
    actor: str = ""
    context: str = ""
    number: str | None = None


@dataclass(frozen=True)
class Display:
    """A card, already projected for its viewer: a title and tone (``colour``), the description's ``lines``,
    full-width ``fields`` and then ``sections``, the footer (finished text or a ``Footer``), an optional ``content``
    line sent beside the card, and an optional ``receipt`` (what the action changed on a sheet). The receipt goes
    under the first ``receipt_at`` lines of the description (0: first), when the card has room for it; one that
    does not fit is left off (engine/discord/cards.py::with_receipt says so to a caller that must deliver it)."""
    title: str
    colour: int
    lines: tuple[str, ...]
    fields: tuple[tuple[str, str], ...]
    footer: str | Footer
    sections: tuple[Section, ...] = ()
    content: str | None = None
    receipt: str = ""
    receipt_at: int = 0
    # A (test id, offer key, explanation) travels with its control on a paged post.
    notes: tuple[str | tuple[int, str, str], ...] = ()


@dataclass(frozen=True)
class Answer:
    subject: Subject | None = None
    options: Options = field(default_factory=dict)
    choice: Choice | None = None


@dataclass(frozen=True)
class LinkNotice:
    """Effective destination asserted by a channel change, frozen before the private receipt."""
    game: str
    campaign_name: str
    effective: tuple[int, str, str] | None  # campaign, supplying channel, name, or no link


@dataclass(frozen=True)
class Post:
    """Publish once in the campaign, using the supplied destinations when links were captured
    before the write. An empty list means no destination and a private delivery warning."""
    text: str
    campaign: int
    targets: tuple[str, ...] | None = None
    prior_links: frozenset[tuple[int, str]] = frozenset()
    notify: tuple[str, ...] = ()
    notice: LinkNotice | None = None

    @classmethod
    def capture(cls, tx, campaign, channel, text, *, notify=()):
        from engine.storage.requests import destinations
        return cls(text, campaign, tuple(target for target, _ in destinations(tx, campaign, channel)), notify=notify)


@dataclass(frozen=True)
class Outcome:
    status: Literal["done", "refused", "needs", "replayed", "cancelled"]
    why: str | None = None
    tests: tuple[int, ...] = ()
    contests: tuple[int, ...] = ()
    events: tuple[int, ...] = ()
    made: Made = field(default_factory=Made)
    redraw: tuple[str, ...] = ()
    say: tuple[Say, ...] = ()
    need: Need | None = None
    confirmation: Confirmation | None = None
    current: Result | Comparison | None = None
    close_question: int | None = None
    successor: int | None = None
    # Post-commit presentation only, never returned on a duplicate delivery.
    detail: object = None
    announcements: tuple[Post, ...] = ()
    retired_posts: tuple[object, ...] = ()
    notify: tuple[str, ...] = ()  # First public receipt or roll only. Never saved in the request receipt.


@dataclass(frozen=True)
class Call(Request):
    """All writes use tx. Time is a UTC epoch second, fixed for this request."""
    rules: Rules = field(kw_only=True)
    now: int = field(kw_only=True)
    confirmed: Confirmation | None = field(kw_only=True)
    dice: Dice = field(kw_only=True)
    journal: Journal = field(kw_only=True)
    tx: Shared = field(kw_only=True)

    @property
    def character(self) -> int | None:
        return self.action.character

    @property
    def authority(self) -> str:
        return self.journal.scope.authority if self.journal.scope else super().authority
