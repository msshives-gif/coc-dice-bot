"""Refusals specific to Call of Cthulhu investigators."""
from __future__ import annotations

from engine.errors import CharacterError, InvalidState
from engine.text.i18n import Msg


class Conflict(CharacterError):
    pass


class AgeChangeAsks(InvalidState):
    """A draft's age change that would undo its applied age band; the message says what, and asks."""


class UnspentPoints(InvalidState):
    """Finishing would forfeit points; the player must confirm explicitly."""

    def __init__(self, occupation: int, interest: int) -> None:
        self.occupation, self.interest = occupation, interest
        super().__init__(Msg("unspent_points", occ=occupation, int=interest))
