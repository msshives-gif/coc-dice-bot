"""Saved progress and the controls at one stop in a guided draft."""
from __future__ import annotations

from dataclasses import dataclass

from engine.table import contracts as c


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    summary: str = ""
    missing: tuple[str, ...] = ()
    available: bool = True


@dataclass(frozen=True)
class Control:
    """A button, a form opener, a selection or a link to another detail of this step."""
    key: str
    label: str
    fields: tuple[c.FormField, ...] = ()
    choices: tuple[c.Entry, ...] = ()
    disabled: bool = False
    detail: str | None = None


@dataclass(frozen=True)
class Panel:
    controls: tuple[Control, ...] = ()
    page: c.Page | None = None


def ordered(tx, character):
    """Empty for a sheet outside the flow. The first incomplete step is its resume point."""
    return c._read("creation_steps", tx, character)


def panel(tx, character, key, detail):
    """The review key can supply a different final action. None there uses ordinary sheet Finish."""
    return c._read("step_view", tx, character, key, detail)
