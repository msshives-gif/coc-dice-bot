"""A picker host and its resolved frame describe where entries come from and where a choice returns."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple
from zlib import crc32


@dataclass(frozen=True)
class Host:
    """A screen of the game's own that opens the picker on one of its lists, and where the picker goes back to.

    The key's code is stored in every ID the picker draws for it, so keep the key stable. The game supplies:
    `revision(tx, character) -> int`, the version a card is taken against (its own sheet revision);
    `take(tx, viewer, entry, kind, revision) -> result`, the write of Take or another of the card's buttons, inside
    the picker's write transaction after the card and the revision were read again; `revision` is the one the card
    was drawn at, for the game's own stale-screen guard (raise a CharacterError to refuse);
    `taken(interaction, character, result)`, the screen after it; `back(interaction, character)`, the way back.
    Optional: `type_it(interaction, character)`, the game's own form for an entry not on the list (drawn as the shared
    "Type it"), `back_label`, a text key naming where the way back goes (the shared Cancel otherwise), and
    `full(tx, viewer)`, the reason Type it is unavailable, or an empty string. With `many`, the list's entries are
    ticked several at a time (its pick_list returns Picks.many) and Save writes them together: `take(tx, viewer,
    keys, "choose", revision)` with the tuple of ticked keys in order, perhaps empty. Multi-pick Type it gets
    a third argument, resume(interaction, added=()), to restore this edition on form return. Stage any
    new keys in the offer without writing or advancing revision. The same checks as a menu press apply."""
    key: str
    list: str  # the list key pick_list and pick_card read
    revision: Callable
    take: Callable
    taken: Callable
    back: Callable
    type_it: Callable | None = None
    back_label: str = ""
    full: Callable | None = None
    many: bool = False

    @property
    def code(self):
        return crc32(f"host\n{self.key}".encode()) % 10**4


class _Frame(NamedTuple):
    """What the place that opened the picker gives it: the list, the revision a card is taken against, the title
    to fall back on, the "list is full" line, its typed form, the way back and the key of its label."""
    list: str
    revision: int
    title: str = ""
    full: str = ""
    type_it: Callable | None = None
    cancel: Callable | None = None
    back_label: str = "action_cancel"
