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
    """A screen's write was refused because the character changed. Draw the current screen instead."""

    def __init__(self, character_id: int, expected: int, current: int) -> None:
        super().__init__(f"character {character_id}: screen drawn at revision {expected}, now {current}")
        self.character_id, self.expected, self.current = character_id, expected, current
