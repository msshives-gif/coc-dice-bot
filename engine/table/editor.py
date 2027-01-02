"""A game's sheet editor page and form declarations."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, TYPE_CHECKING

from engine.table.records import Scalar

if TYPE_CHECKING:
    from engine.table.contracts import Page
    from engine.table.typed_box import Ordered


@dataclass(frozen=True)
class RowChoice:
    """Choose a row action after comparing its consequences. Each path uses the normal writer."""
    label: str
    preview: str
    options: tuple[tuple[str, str], ...]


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
    refresh_on_form: bool = False  # campaign limits can change without a sheet revision
    retry_forms: tuple[EditorButton, ...] = ()  # forms normally opened from a different step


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
    ordered: Ordered | None = None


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
    box: tuple[str, ...] = ()
    replaces: tuple[tuple[str, str], ...] = ()  # retired key and button caption

    def __post_init__(self):
        if self.box and (self.fields or len(set(self.box)) != len(self.box)):
            raise ValueError("Box requires distinct values and no other inputs")
        if len(self.fields) > 5:
            raise ValueError("Too many fields in form " + self.key)


@dataclass(frozen=True)
class Combined:
    """One current box and the exact value scopes of its retired confirmations."""
    key: str
    groups: dict[str, tuple[str, ...]]

    @property
    def keys(self):
        return tuple(k for group in self.groups.values() for k in group)

    def form(self):
        from engine.text.i18n import render
        old = tuple((k, render("form_" + k)) for k in self.groups)
        return Form(self.key, "always", (), box=self.keys, replaces=old)

    def resolve(self, key, forms):
        if key in self.groups:
            return self.key, self.groups[key]
        return key, forms.get(key, ())
