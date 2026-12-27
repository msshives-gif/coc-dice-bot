"""Declarations limiting the writes and versions one journal action may produce."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from sqlite3 import Connection
from types import MappingProxyType

from engine.storage.one_tx import Shared

Reader = Connection | Shared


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
