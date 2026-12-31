"""A game's sheet editor page and form declarations."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, TYPE_CHECKING

from engine.table.records import Scalar

if TYPE_CHECKING:
    from engine.table.contracts import Page


@dataclass(frozen=True)
class EditorButton:
    key: str
    title: str
    row: int
    route: Literal["form", "page", "section", "write", "link"]
    emoji: str = ""
    style: str = "secondary"
    disabled: bool = False
    index: int = 0
    page: str = ""
    refresh_terms: bool = False  # a stale Confirm can offer fresh terms on the new revision
    defer_update: bool = False  # a private link that always redraws and never opens a form


@dataclass(frozen=True)
class Editor:
    page: Page
    revision: int
    token: str
    buttons: tuple[EditorButton, ...]
    menu: str = ""
    options: tuple[tuple[str, str, str, bool], ...] = ()
    placeholder: str = ""
    actions: tuple[EditorButton, ...] = ()  # destinations in one menu, alongside any value picker
    actions_title: str = ""
    forward: str = ""  # the one unfinished step


@dataclass(frozen=True)
class FormField:
    key: str
    what_blank_does: str
    row: int | None = None
    required: bool = False
    maximum: int | None = None
    placeholder: str = ""
    paragraph: bool = False
    style: Literal["short", "paragraph", "number", "signed"] = "short"
    caption: str = ""
    initial: Scalar = None
    original: bool = False  # carry the shown parts of a compound input to its writer


@dataclass(frozen=True)
class Form:
    key: str
    when: str  # "always", "draft", "ready", a creation step, or "section" (opened only from a section)
    fields: tuple[FormField, ...]
    token: str = ""
    title: str = ""
    revision: int | None = None
    shown: dict = field(default_factory=dict)
    before: str = ""
    question: int | None = None
    unsaved_label: str = ""  # opt in to echoing changed short inputs on a private refusal

    def __post_init__(self):
        if len(self.fields) > 5:
            raise ValueError("Too many fields in form " + self.key)
