"""Saved progress and the controls at one stop in a guided draft."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from engine.table import contracts as c, ticks
from engine.table.outcomes import refuse
from engine.table.records import Outcome
from engine.text import limits


def _index(value, low=0, high=65535):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Expected a step index in {low}..{high}")


@dataclass(frozen=True)
class Subpage:
    """A game-assigned key and up to two bounded indices. Never a typed answer."""
    key: int
    first: int = 0
    second: int = 0

    def __post_init__(self):
        _index(self.key, 1, 255)
        _index(self.first)
        _index(self.second)


@dataclass(frozen=True)
class Question:
    """One already stored proposal. The game reads and settles its own question."""
    number: int

    def __post_init__(self):
        _index(self.number, 1, 2**63-1)


@dataclass(frozen=True)
class Target:
    """A named step or one of stay, review, editor."""
    step: str
    detail: Subpage | Question | str = ""
    page: int = 0

    def __post_init__(self):
        _index(self.page)
        if self.step == "review" and self.detail:
            raise ValueError("Review target.detail is unsupported")


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    summary: str = ""
    missing: tuple[str, ...] = ()
    available: bool = True
    position: int = 0  # stable display sort only, independent of resume, Back and Next
    code: int | None = None  # stable across reordering and releases, zero is Review
    resume: bool = False  # optional stop to visit before the next required answer

    stage: tuple[int, int] | None = None
    numbered: bool = True

    def __post_init__(self):
        if self.stage is not None:
            number, count = self.stage
            if not 1 <= number <= count:
                raise ValueError("Invalid step number or count")
        if self.code is not None:
            _index(self.code, 1)


@dataclass(frozen=True)
class Control:
    """A button, a form opener, a selection or a link to another detail of this step."""
    key: str
    label: str
    fields: tuple[c.FormField, ...] = ()
    choices: tuple[c.Entry, ...] = ()
    disabled: bool = False
    detail: str | Subpage | Question | None = None
    to: Target | None = None
    after: Target | None = None
    picker: str = ""  # registered host key, with a step return
    host: bool = False  # invoke the checked step_action adapter, not a navigation link
    confirm: bool = False  # plain button using the sheet writer's restartable confirmation
    kind: Literal["step", "commit", "discard", "plain"] = "plain"
    finished_notice: str = ""  # response if this old control outlives the draft
    many: ticks.Many | None = None
    categories: tuple[tuple[str, str], ...] = ()  # named menus sharing one editable allowance

    def __post_init__(self):
        if len(self.fields) > limits.OPTIONS or len({f.key for f in self.fields}) != len(self.fields):
            raise ValueError("A field menu needs distinct keys and at most 25 entries")
        if self.categories:
            names = {k for k, _ in self.categories}
            if not self.many or len(names) != len(self.categories) or names != {e.category for e in self.choices}:
                raise ValueError("Categorized ticks need one caption per category")
        if self.many is not None:
            keys = {e.key for e in self.choices}
            if (ticks.checked(self.many).least or not keys or len(keys) != len(self.choices)
                    or self.fields or self.detail is not None or self.after or self.to or self.disabled
                    or any(e.disabled for e in self.choices)):
                raise ValueError("Step ticks require distinct, live choices and allow partial saves")
        if self.kind not in ("step", "commit", "discard", "plain"):
            raise ValueError("Unknown step control kind")
        if self.confirm and (self.host or self.picker or self.after or self.to or self.fields
                             or self.choices or self.detail is not None):
            raise ValueError("A confirmed step requires a plain button")
        if self.picker and (self.host or self.after or self.to or self.fields or self.choices or self.detail is not None):
            raise ValueError("Control.picker names one standalone picker host")
        if self.host and (self.after or self.to or self.fields or self.choices or self.detail is not None):
            raise ValueError("Control.host requires a plain button")


@dataclass(frozen=True)
class Pending:
    """Immutable live text (the host may serialize its terms) or a question, at the original revision."""
    revision: int
    value: str | Question

    def __post_init__(self):
        _index(self.revision, 0, 2**63-1)
        if not isinstance(self.value, (str, Question)):
            raise ValueError("Expected live text or a question")


@dataclass(frozen=True)
class Preview:
    """A game strip, optionally bound to a pending value with a guarded Back."""
    save: Control
    edit: Control | None = None
    cancel: Control | None = None
    pending: Pending | None = None
    reason: str = ""
    dirty: bool = False
    back: bool = True
    exit: str = ""  # live Cancel and Discard call the host with this key
    prompt: str = "preview_leave"
    discard: str = "preview_discard"
    keep: str = "preview_keep"

    def __post_init__(self):
        if not self.pending and (not self.edit or not self.cancel or self.exit or self.dirty or not self.back):
            raise ValueError("Optional Preview actions need Preview.pending")
        if self.pending:
            if not self.cancel and not self.back:
                raise ValueError("Preview needs cancel or back")
            if self.dirty and not self.back:
                raise ValueError("Preview.dirty requires back")
            if self.cancel and not self.exit and self.cancel.to is None and self.cancel.detail is None:
                raise ValueError("Preview.cancel needs a destination")
            if self.exit and (isinstance(self.pending.value, Question) or
                              self.cancel and (self.cancel.to or self.cancel.detail is not None)):
                raise ValueError("Preview.exit is a live host exit, without a second cancel destination")
            for name, item in (("save", self.save), ("edit", self.edit), ("cancel", self.cancel)):
                if item and (item.host or item.picker or item.fields or item.choices or (name != "save" and item.after)
                             or (name != "cancel" and (item.to or item.detail is not None))):
                    raise ValueError(f"Preview.{name} needs a plain button")
            if self.cancel and self.cancel.disabled:
                raise ValueError("Preview.cancel must allow leaving")
            if self.save.disabled and not self.reason:
                raise ValueError("Explain why Save is unavailable")


@dataclass(frozen=True)
class Finding:
    """Ordered by the host. A visible label need not be unique or name the action."""
    key: str
    title: str
    target: Target | None = None
    reason: str = ""
    disabled: bool = False
    action: bool = False
    missing: tuple[str, ...] = ()

    def __post_init__(self):
        if self.action and self.target:
            raise ValueError("Finding.action and target are exclusive")
        if not self.key or not self.title:
            raise ValueError("Each finding needs a key and a title")
        if (not (self.target or self.action) or self.disabled) and not self.reason:
            raise ValueError("Explain a finding without an available action")
        if self.target and self.target.step in ("review", "stay", ""):
            raise ValueError("A fix must name a step or the editor")


@dataclass(frozen=True)
class Panel:
    controls: tuple[Control, ...] = ()
    page: c.Page | None = None
    preview: Preview | None = None
    finish: Control | None = None
    jumps: tuple[str, ...] = ()  # allowed step keys for the jump menu
    hint: str = ""  # localized way back to the host
    parent: Target | None = None
    findings: tuple[Finding, ...] | None = None  # None keeps the per-step Review

    def __post_init__(self):
        if self.groups():
            keys = [a.key for a in self.actions()]
            if "take" in keys or len(keys) != len(set(keys)):
                raise ValueError("Step tick controls need distinct keys and reserve take")
        if len(self.jumps) > 25:
            raise ValueError("Panel.jumps allows at most 25 destinations")
        if self.finish and self.finish.choices:
            raise ValueError("Panel.finish requires a button, not choices")
        if self.findings is not None and len({f.key for f in self.findings}) != len(self.findings):
            raise ValueError("Panel.findings requires distinct keys")
        if self.preview and self.preview.pending:
            if self.finish or self.jumps or self.findings is not None or any(not c.host for c in self.controls):
                raise ValueError("Bound Panel.preview only composes with host controls")
        if any(c.to and c.to.step == "stay" for c in self.controls):
            raise ValueError("Control.to needs a destination")

    def groups(self):
        return {a.key: a for a in self.controls if a.many}

    def actions(self):
        items = self.controls
        if self.preview:
            items += tuple(c for c in (self.preview.save, self.preview.edit, self.preview.cancel) if c)
        if self.finish:
            items += (self.finish,)
        return items


def saved_answers(raw, *, omit=()):
    """Describe obsolete records without looking up any names in the current tables."""
    def show(value):
        if isinstance(value, dict):
            return " · ".join(f"{k.replace('_', ' ')} {show(v)}" for k, v in value.items()
                              if k not in omit and v not in (None, "", [], {}))
        if isinstance(value, list):
            return ", ".join(map(show, value))
        return str(value)

    return show(json.loads(raw)) or "—"


def paused(typed, restart, *lines, installed=True, findings=None):
    """Only exits from obsolete tables. Neither choice interprets the saved answers."""
    controls = [typed]
    if installed:
        controls.append(Control("restart", restart, confirm=True, kind="discard"))
    return Panel(tuple(controls), c.Page("", (), lines, "", ()), findings=findings)


def valid(tx, character, key, detail, page):
    """Coded flows check recovered and live destinations against current game data."""
    return c._read("step_valid", tx, character, key, detail, page)


def ordered(tx, character):
    """Empty for a sheet outside the flow. The first incomplete step is its resume point."""
    return c._read("creation_steps", tx, character)


def panel(tx, character, key, detail):
    """Review can supply its own final action. None uses sheet Finish only with step_finish."""
    return c._read("step_view", tx, character, key, detail)


@dataclass(frozen=True)
class Verdict:
    """Live guidance replaces the saved progress while dirty. Use a localized refusal for blocked."""
    lines: tuple[str, ...] = ()
    blocked: str = ""
    omitted: tuple[tuple[str, str], ...] = ()  # (group, choice) hidden by the current combination
    remaining: str = ""  # alternative ways to finish, when the menu maxima aren't additive


def verdict(tx, character, step, selections):
    return c._read("step_ticks", tx, character, step, selections)


def count_only(tx, character, step, selections):
    """For hosts whose only tick restriction is the declared allowance."""
    return Verdict()


def checked_step(tx, panel, change, invalid, *, bad_fields=None):
    if change.data.get("control") == "take":
        return checked_ticks(tx, panel, change, invalid)
    return checked(panel, change, invalid, bad_fields=bad_fields)


def excess(group, keys):
    """Use the save limit even if a menu permits extra ticks while editing."""
    return max(0, len(keys) - group.many.most)


def checked_ticks(tx, panel, change, invalid, *, judge=verdict):
    """Recheck the whole offer under lock, including unchanged groups and game limits."""
    groups = panel.groups()
    values = change.data.get("ticks")
    if (not groups or change.fields or change.data.get("choice") or change.data.get("control") != "take"
            or not isinstance(values, dict) or groups.keys() != values.keys()):
        return None, refuse(invalid)
    dirty = False
    for key, group in groups.items():
        keys = values[key]
        if (not isinstance(keys, (list, tuple))
                or not all(isinstance(k, str) for k in keys) or len(keys) != len(set(keys))
                or not set(keys) <= {e.key for e in group.choices}):
            return None, refuse(invalid)
        if over := excess(group, keys):
            if group.categories:
                return None, refuse("ticks_over", count=over, most=group.many.most)
            return None, refuse(invalid)
        dirty |= set(keys) != set(group.many.ticked)
    if not dirty:
        return None, refuse(invalid)
    picks = {key: list(values[key]) for key in groups}
    result = judge(tx, change.target, change.data["step"], picks)
    if result.blocked:
        return None, Outcome("refused", why=result.blocked)
    return picks, None


def checked(panel, change, invalid, *, bad_fields=None):
    """Accept only a live writer action. Pass a panel rebuilt under the write lock."""
    key = change.data.get("control")
    control = next((a for a in panel.actions() if a.key == key and not a.many and not a.disabled and not a.to
                    and a.detail is None and not a.host and not a.picker), None)
    if not control or change.data.get("choice", "") not in ([e.key for e in control.choices] or [""]):
        return None, refuse(invalid)
    fields = {e.key: e.value for e in change.fields}
    expected = control.fields
    if len(expected) > limits.FORM_FIELDS:
        if not 1 <= len(change.fields) <= limits.FORM_FIELDS:
            return None, refuse(bad_fields or invalid)
        expected = tuple(f for f in expected if f.key in fields)
    if (len(fields) != len(change.fields) or fields.keys() != {f.key for f in expected} or any(
            not isinstance(fields[f.key], str) or (f.required and not fields[f.key].strip())
            or (not f.paragraph and not fields[f.key].isprintable())
            or f.maximum is not None and len(fields[f.key]) > f.maximum for f in expected)):
        return None, refuse(bad_fields or invalid)
    return fields, None


def roll_receipt(lines, heading, escape, *, private=False, hidden=""):
    """Keep the public readings together, with optional private results or a notice."""
    rolls = [escape(line["new"]) for line in lines if line["key"] == "creation_roll"]
    pairs = [line["new"] for line in lines if line["key"] == "creation_pair"]
    if private:
        rolls.extend(map(escape, pairs))
    elif pairs and hidden:
        rolls.append(hidden)
    return [heading, *rolls] if rolls else []
