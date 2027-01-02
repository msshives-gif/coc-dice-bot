"""A campaign's rule vocabulary, read-only quote and versioned, in-memory edits."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Literal

from engine.errors import InvalidState
from engine.table import contracts
from engine.table.console_text import mention
from engine.text import limits, refusals
from engine.text.i18n import Msg, render

Effect = Literal["rolls", "creation", "join", "sheets", "posts"]


@dataclass(frozen=True)
class Switch:
    key: str
    name: str
    affects: Effect
    kind: Literal["flag", "choice", "number", "fixed"] = "flag"
    values: tuple = (False, True)
    captions: tuple[str, ...] = ("cr_off", "cr_on")
    low: int | None = None
    high: int | None = None
    visible: Callable | None = None
    hidden: str = ""
    detail: str = ""

    def shown(self, values):
        return not self.visible or self.visible(values)

    def label(self, lang):
        return render(self.name, lang)

    def value(self, value, lang):
        if self.kind == "number":
            return str(value)
        if value not in self.values:
            # A fixed profile from another installation must never show our default in its place.
            return render("cr_unknown", lang)
        return render(self.captions[self.values.index(value)], lang)

    def accepts(self, value):
        if self.kind == "number":
            return type(value) is int and self.low <= value <= self.high and (not self.values or value in self.values)
        return self.kind != "fixed" and any(type(value) is type(v) and v == value for v in self.values)


@dataclass(frozen=True)
class Check:
    warnings: tuple = ()
    named: bool = False
    block: Msg | None = None
    notify: tuple = ()
    # Include identities that might change without changing any visible name.
    subjects: tuple = ()
    public: str = ""


class Changed(Exception):
    """A newer version or a different set of consequences requires a new Save."""


def rules():
    return contracts._function("campaign_rules")()


@dataclass(frozen=True)
class Rules:
    switches: tuple[Switch, ...]
    check: Callable
    decode: Callable | None = None
    adjust: Callable | None = None
    external: Callable | None = None
    warning: str = "cr_warning"

    def __post_init__(self):
        if not self.switches or len({s.key for s in self.switches}) != len(self.switches):
            raise ValueError("Campaign switches need distinct keys")
        choices = sum(s.kind == "choice" for s in self.switches)
        flags = sum(s.kind == "flag" for s in self.switches)
        if choices > 2 or choices + (flags + limits.OPTIONS - 1) // limits.OPTIONS > 4:
            raise ValueError("Campaign switches need more menu rows than one screen can hold")

    def values(self, profile):
        if isinstance(profile, dict):
            return profile
        return {s.key: getattr(profile, s.key) for s in self.switches}

    @property
    def fixed(self):
        return all(s.kind == "fixed" for s in self.switches)

    def listing(self, values, lang, *, before=None, compact=False):
        lines, hidden = [], {}
        for s in self.switches:
            if not s.shown(values):
                hidden[s.hidden] = None
                continue
            value = s.value(values[s.key], lang)
            line = f"{s.label(lang)}: {value}"
            if not compact:
                line += " · " + render("cr_" + s.affects, lang)
                if s.detail:
                    line += " · " + render(s.detail, lang)
            if before and before[s.key] != values[s.key]:
                line = "**" + line + "** " + render("cr_unsaved", lang)
            lines.append(line)
        if not compact:
            lines.extend(render(key, lang) for key in hidden)
        if self.fixed:
            lines.append(render("cr_fixed", lang))
        return (" · " if compact else "\n").join(lines)

    def changes(self, before, after, lang, *, include_flags=True):
        return [f"{s.label(lang)}: {s.value(before[s.key], lang)} → {s.value(after[s.key], lang)}"
                for s in self.switches if (include_flags or s.kind != "flag") and before[s.key] != after[s.key]]

    def checked(self, tx, campaign, before, after):
        for s in self.switches:
            if before[s.key] != after[s.key] and (not s.shown(after) or not s.accepts(after[s.key])):
                raise InvalidState(refusals.message("gone"))
        return self.check(tx, campaign, before, after)


@dataclass(frozen=True)
class Draft:
    version: int
    before: dict
    values: dict
    check: Check = Check()
    explicit: frozenset[str] = frozenset()

    @property
    def dirty(self):
        return self.before != self.values

    def edit(self, spec, edits, lang, notes):
        # A tick menu submits all flags. Only a real change overrides a dependent default.
        explicit = self.explicit.union(k for k, v in edits.items() if self.values[k] != v)
        values = {**self.before, **{k: self.values[k] for k in explicit}, **edits}
        if spec.adjust:
            spec.adjust(self.before, values, explicit)
        for s in spec.switches:
            if not s.shown(values):
                if values[s.key] != self.before[s.key]:
                    notes.append(render("cr_hidden", lang, switch=s.label(lang)))
                values[s.key] = self.before[s.key]
                explicit = explicit.difference((s.key,))
        return replace(self, values=values, explicit=explicit)

    def preview(self, spec, tx, cid):
        check = spec.checked(tx, cid, self.before, self.values) if self.dirty else Check()
        return replace(self, check=check)

    def refresh(self, spec, tx, cid, current, lang, notes, *, viewer=None, retry=None):
        """Replay intervening versions, including a switch changed and changed back."""
        touched = {}
        previous = self.before
        actor = "host"
        rows = tx.execute("SELECT settings, created_by FROM campaign_settings WHERE campaign_id=? "
                          "AND version>? AND version<=? ORDER BY version", (cid, self.version, current.version))
        outside = spec.external(tx, cid, self.before, current.version - self.version) if spec.external else None
        for raw, actor in rows:
            stored = spec.values(spec.decode(raw)) if spec.decode else current.before
            if outside:
                stored.update(next(outside))
            for s in spec.switches:
                if stored[s.key] != previous[s.key]:
                    touched[s.key] = actor
            previous = stored
        for s in spec.switches:
            k = s.key
            if self.before[k] != current.before[k]:
                touched.setdefault(k, actor)
        # Treat the intervening saves as deliberate edits, even if a value changed back.
        kept = {k: self.values[k] for k in self.explicit if k not in touched}
        merged = replace(current, explicit=self.explicit.union(touched))
        hidden = []
        merged = merged.edit(spec, kept, lang, hidden).preview(spec, tx, cid)
        # A local choice may hide a field that the other copy still offered.
        typed, skipped = retry(merged.values) if retry else ({}, ())
        for s in spec.switches:
            k = s.key
            if k in touched and k not in skipped:
                replaced = s.kind == "number" and self.values[k] not in (self.before[k], current.before[k])
                code = "cr_replaced" if replaced else "cr_newer"
                if str(touched[k]) == str(viewer):
                    code += "_self"
                notes.append(render(code, lang, user=mention(touched[k]), switch=Msg(s.name),
                                    old=self.values[k], value=s.value(current.before[k], lang)))
                if k in typed and typed[k] != current.before[k]:
                    notes.append(render("cr_typed", lang, value=typed[k], button=Msg("cr_numbers"), save=Msg("cr_save")))
        notes.extend(hidden)
        return merged


def saved(svc, cid, spec):
    version, profile = svc._rules(cid)
    values = spec.values(profile)
    return Draft(version, values, values)
