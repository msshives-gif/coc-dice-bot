"""Errors shared by investigator, campaign and play actions."""
from __future__ import annotations


class CharacterError(Exception):
    """Base class. ``str(err)`` is safe to show to the user."""


class NotFound(CharacterError):
    pass


class ValidationError(CharacterError):
    pass


class InvalidState(CharacterError):
    pass


class StaleScreen(Exception):
    """A screen's write was refused because the investigator changed after the screen was drawn (another
    panel or command wrote in between): the revision the screen carried (``expected``) is not the stored
    one (``current``). Nothing was written. Not a CharacterError on purpose: the screens' ordinary error
    handling would show it as text, and a stale screen is redrawn instead (docs/PULP.md "Out-of-date
    screens")."""

    def __init__(self, investigator_id: int, expected: int, current: int) -> None:
        super().__init__(f"investigator {investigator_id}: screen drawn at revision {expected}, now {current}")
        self.investigator_id, self.expected, self.current = investigator_id, expected, current
