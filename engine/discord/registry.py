"""Discord registrations made once at import or startup, before requests begin."""
from collections.abc import Callable
from typing import Generic, TypeVar

from engine import launch

T = TypeVar("T")


class PerGame(Generic[T]):
    """Keep the separate launch's actual container, including any replacement by a caller."""

    def __init__(self, factory: Callable[[], T]):
        self.factory = factory
        self.by_game: dict[str, T] = {}

    def get(self, separate: T) -> T:
        if not launch._universal:
            return separate
        key = launch.current().key
        if key not in self.by_game:
            self.by_game[key] = self.factory()
        return self.by_game[key]


# A command builder and the client that receives a press can be different objects.
# Only separate launches own the set on the bot.
_sheet_changes = PerGame(set)


def sheet_changes(bot):
    return _sheet_changes.get(getattr(bot, "sheet_changes", ()))
