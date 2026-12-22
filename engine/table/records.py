"""Values shared by writers, readers and the caller that will display the result."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from engine.storage.one_tx import Shared

if TYPE_CHECKING:
    from engine.table.journal import Journal


Place = Literal["channel", "private", "refusal"]
Authority = Literal["owner", "anyone"]
Scalar = str | int | None
Price = tuple[dict[str, int], ...]
Dice = Callable[[int, int], list[int]]


@dataclass(frozen=True)
class Viewer:
    user: str
    character: int | None = None


@dataclass(frozen=True)
class Rules:
    values: dict[str, object]
    version: int


@dataclass(frozen=True)
class Version:
    kind: str
    id: int
    version: int


@dataclass(frozen=True)
class Offer:
    price: Price
    until: int | None
    reads: tuple[Version, ...]


@dataclass(frozen=True)
class Expect:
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


@dataclass(frozen=True)
class Request:
    request: str
    actor: str
    channel: str
    action: Action
    expect: Expect = field(default_factory=Expect)
    campaign: int | None = None

    @property
    def authority(self) -> Authority:
        return "owner" if self.action.character is not None else "anyone"


@dataclass(frozen=True)
class Subject:
    kind: str
    key: str
    label: str
    value: int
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


@dataclass(frozen=True)
class Outcome:
    status: Literal["done", "refused", "needs", "replayed"]
    why: str | None = None
    tests: tuple[int, ...] = ()
    contests: tuple[int, ...] = ()
    events: tuple[int, ...] = ()
    made: Made = field(default_factory=Made)
    redraw: tuple[str, ...] = ()
    say: tuple[Say, ...] = ()
    need: Need | None = None
    confirmation: Confirmation | None = None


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
