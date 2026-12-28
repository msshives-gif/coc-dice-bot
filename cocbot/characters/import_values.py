"""The sheet import context marks writes of a draft’s original skill values."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

# set only while /character import writes the sheet's own skill values (cocbot.export.import_draft),
# the one writer the new-skill gates let through on an imported draft: what a sheet brought in is kept, and
# Finish stops on what it must; every later route that sets a skill on that draft is gated as on any other draft
_SHEET_VALUES: ContextVar[bool] = ContextVar("sheet_values", default=False)


@contextmanager
def sheet_values():
    token = _SHEET_VALUES.set(True)
    try:
        yield
    finally:
        _SHEET_VALUES.reset(token)
