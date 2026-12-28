"""Build, throw and replay ordered pools. Games supply faces, labels and rule order.

Set-aside dice cannot return, and callers cannot set a chosen face. Rule operands
must appear on faces, so fixed contributions alone cannot declare them. Games
decide how often a die can trigger extra draws and enforce any explosion cap.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from engine.table.records import Dice, Throw


Face = tuple[tuple[str, int], ...]
Rule = tuple[Literal["also"], str, str, int] | tuple[Literal["cancel"], str, str, str]


@dataclass(frozen=True)
class Kind:
    """One die type with a symbol-count tuple per face in draw order, empty for a blank."""

    key: str
    sides: int
    faces: tuple[Face, ...]

    def __post_init__(self):
        if self.sides < 1 or len(self.faces) != self.sides:
            raise ValueError("wrong face count")


@dataclass(frozen=True)
class Die:
    """A draw with a stable one-based ID and optional parent ID.
    Format 1 stores pending as false even though only completed draws are recorded.
    """

    id: int
    kind: str
    sides: int
    face: int
    symbols: Face
    step: int
    why: str
    parent: int | None = None
    retired: bool = False
    pending: bool = False


def tally(pairs):
    """Sum repeated symbol-count pairs and treat absent symbols as zero."""
    counts = Counter()
    for key, count in pairs:
        counts[key] += count
    return counts


def check_rules(symbols, rules):
    """Check rule operands against declared symbols and reserve distinct net keys."""
    used = set(symbols)
    for op, a, b, value in rules:
        if a not in used or b not in used:
            raise ValueError("undeclared symbol")
        if op not in ("also", "cancel") or (op == "also" and type(value) is not int):
            raise ValueError("unknown rule")
    for op, _, _, key in rules:
        if op == "cancel":
            if not isinstance(key, str) or key in used:
                raise ValueError("duplicate net key")
            used.add(key)


@dataclass(frozen=True)
class Rules:
    """Bind the ordered operations to the entire face vocabulary before any draw."""
    kinds: dict[str, Kind]
    steps: tuple[Rule, ...]

    def __post_init__(self):
        if any(key != kind.key for key, kind in self.kinds.items()):
            raise ValueError("wrong kind key")
        check_rules((s for k in self.kinds.values() for f in k.faces for s, _ in f), self.steps)


def combine(dice, fixed, rules: Rules):
    """Raw includes fixed contributions. Apply each rule to the running counts."""
    raw = tally(p for d in dice if not (d.retired or d.pending) for p in d.symbols)
    raw.update(tally(fixed))
    if not isinstance(rules, Rules):
        raise ValueError("bind rules to kinds first")
    net = raw.copy()
    for op, a, b, value in rules.steps:
        if op == "also":
            net[b] += net[a] * value
        else:
            if value in raw:
                raise ValueError("net key conflicts with a contribution")
            net[value] = net.pop(a, 0) - net.pop(b, 0)
    return raw, net


@dataclass(frozen=True)
class Step:
    """A pool edit with the ordered slot changes and any added or ignored excess."""

    action: str
    kind: str
    count: int
    why: str
    target: str = ""
    excess: str = "ignore"
    ignored: int = 0
    added: int = 0
    changes: tuple[tuple[int, str], ...] = ()


@dataclass(frozen=True)
class After:
    """A selection among dice already drawn. IDs are one-based and never reused."""

    action: str
    ids: tuple[int, ...]
    why: str
    symbol: str = ""
    kind: str | None = None


@dataclass(frozen=True)
class Slot:
    """A position in draw order with the step, reason and optional parent that created it."""

    kind: str
    step: int
    why: str
    parent: int | None = None


class Build:
    """Add at any time, replace or remove only before drawing, then select drawn dice.
    Throw all new slots before making another selection.
    """

    def __init__(self):
        self.trace: list[Step | After] = []
        self.slots: list[Slot] = []
        self.dice: tuple[Die, ...] = ()

    def add(self, kind, n, why):
        """Append slots for the next throw, even after earlier draws."""
        self._change("add", kind, n, why)

    def replace(self, source, target, n, why, *, excess: Literal["add", "ignore"]):
        """Before drawing, swap in place. For excess swaps, add a source or skip the rest."""
        self._change("replace", source, n, why, target, excess)

    def remove(self, kind, n, why):
        """Before drawing, remove the first matching slots and record any shortfall."""
        self._change("remove", kind, n, why)

    def _change(self, action, kind, n, why, target="", excess="ignore"):
        if self.dice and action != "add":
            raise ValueError("cannot rebuild drawn slots")
        if type(n) is not int or n < 0 or action not in ("add", "remove", "replace"):
            raise ValueError("invalid step")
        if excess not in ("add", "ignore") or (action == "replace" and (not target or target == kind)):
            raise ValueError("invalid replacement")
        step = len(self.trace) + 1
        ignored = added = 0
        changes = []
        for i in range(n):
            if action == "add":
                changes.append((len(self.slots) + 1, kind))
                self.slots.append(Slot(kind, step, why))
                continue
            index = next((j for j, slot in enumerate(self.slots) if slot.kind == kind), None)
            if index is None:
                if action == "replace" and excess == "add":
                    changes.append((len(self.slots) + 1, kind))
                    self.slots.append(Slot(kind, step, why))
                    added += 1
                    continue
                ignored = n - i
                break
            changes.append((index + 1, target))
            if action == "remove":
                self.slots.pop(index)
            else:
                self.slots[index] = Slot(target, step, why)
        self.trace.append(Step(action, kind, n, why, target, excess, ignored, added, tuple(changes)))

    def keep(self, ids, why):
        """Set aside every active die except those selected by ID."""
        self._after(After("keep", tuple(ids), why))

    def set_aside(self, ids, why):
        """Permanently exclude the selected dice from the tally and later selections."""
        self._after(After("set_aside", tuple(ids), why))

    def reroll(self, ids, why):
        """Retire the selected dice and queue one linked replacement per ID in order."""
        self._after(After("reroll", tuple(ids), why))

    def extra(self, parent, symbol, why, *, kind: str | None = None):
        """Queue one child per triggering ID, accepting a single ID or an ordered batch.
        Parents stay active. Each child inherits its parent's kind unless a kind is given.
        """
        ids = (parent,) if isinstance(parent, int) else tuple(parent)
        self._after(After("extra", ids, why, symbol, kind))

    def _after(self, step):
        if not self.dice or len(self.dice) != len(self.slots):
            raise ValueError("finish drawing before selecting dice")
        active = {d.id: d for d in self.dice if not d.retired}
        ids = step.ids
        if any(type(i) is not int or i not in active for i in ids) or len(set(ids)) != len(ids):
            raise ValueError("invalid selection")
        if step.action == "extra":
            if not ids or any(tally(active[i].symbols)[step.symbol] <= 0 for i in ids):
                raise ValueError("missing source symbol")
        elif step.action in ("keep", "set_aside", "reroll") and not step.symbol and step.kind is None:
            retire = set(active).difference(ids) if step.action == "keep" else set(ids)
            self.dice = tuple(replace(d, retired=True) if d.id in retire else d for d in self.dice)
        else:
            raise ValueError("invalid selection step")
        self.trace.append(step)
        if step.action in ("reroll", "extra"):
            for i in ids:
                kind = active[i].kind if step.kind is None else step.kind
                self.slots.append(Slot(kind, len(self.trace), step.why, i))

    @classmethod
    def replay(cls, trace, draw=None):
        """Rebuild the trace, calling draw(build) before each selection to supply its dice."""
        build = cls()
        for step in trace:
            if isinstance(step, After):
                if draw is None:
                    raise ValueError("missing draws for selection")
                draw(build)
                build._after(step)
                continue
            build._change(step.action, step.kind, step.count, step.why, step.target, step.excess)
            if build.trace[-1] != step:
                raise ValueError("inconsistent trace")
        return build


def _die(index, slot, kind, face):
    if type(face) is not int or not 1 <= face <= kind.sides:
        raise ValueError("invalid face")
    return Die(index, kind.key, kind.sides, face, kind.faces[face - 1], slot.step, slot.why, slot.parent)


def throw(build: Build, kinds: dict[str, Kind], dice: Dice) -> tuple[Die, ...]:
    """Draw only new slots and return the complete history, including set-aside dice."""
    result = list(build.dice)
    for slot in build.slots[len(result):]:
        kind = kinds.get(slot.kind)
        if kind is None or kind.key != slot.kind:
            raise ValueError("wrong kind key")
        face, = dice(1, kind.sides)
        result.append(_die(len(result) + 1, slot, kind, face))
    build.dice = tuple(result)
    return build.dice


@dataclass(frozen=True)
class Reading:
    """A self-contained roll with its original kinds, trace, counts, outcome and labels."""

    content: str
    rules_version: int
    kinds: dict[str, Kind]
    trace: tuple[Step | After, ...]
    dice: tuple[Die, ...]
    fixed: Face
    rules: tuple[Rule, ...]
    raw: Counter
    net: Counter
    outcome: dict
    labels: dict


def check_draws(reading: Reading, throws: tuple[Throw, ...]):
    """Replay one Throw per die in draw order, including retired dice and their replacements.
    Check each die against the trace, including its kind, symbols, parent and retirement.
    """
    if len(throws) != len(reading.dice):
        raise ValueError("wrong draw count")
    draws = iter(throws)

    def recorded(count, sides):
        draw = next(draws, None)
        if draw is None or draw.sides != sides or len(draw.faces) != count:
            raise ValueError("wrong draw")
        return draw.faces

    def draw(build):
        return throw(build, reading.kinds, recorded)

    build = Build.replay(reading.trace, draw)
    for i, (expected, die) in enumerate(zip(draw(build), reading.dice, strict=True), 1):
        if expected != die:
            raise ValueError(f"draw mismatch at {i}")


def to_record(reading: Reading) -> dict:
    """Encode a reading as a format 1 record suitable for JSON storage."""
    # dataclasses.asdict reconstructs Counter from pairs as if they were individual keys.
    return dict(pool=1, content=reading.content, rules_version=reading.rules_version,
                kinds={key: asdict(kind) for key, kind in reading.kinds.items()},
                trace=[asdict(step) for step in reading.trace], dice=[asdict(die) for die in reading.dice],
                fixed=reading.fixed, rules=reading.rules, raw=dict(reading.raw), net=dict(reading.net),
                outcome=reading.outcome, labels=reading.labels)


def _pairs(pairs):
    return tuple((key, n) for key, n in pairs)


def _step(s):
    if "ids" in s:
        return After(**dict(s, ids=tuple(s["ids"])))
    return Step(**dict(s, changes=_pairs(s["changes"])))


def from_record(record: dict) -> Reading:
    """Restore a reading and verify its counts. Use check_draws to verify the trace."""
    if record["pool"] != 1:
        raise ValueError("unknown pool format")
    kinds = {key: Kind(k["key"], k["sides"], tuple(map(_pairs, k["faces"])))
             for key, k in record["kinds"].items()}
    dice = tuple(Die(**dict(d, symbols=_pairs(d["symbols"]))) for d in record["dice"])
    fixed = _pairs(record["fixed"])
    rules = tuple(tuple(r) for r in record["rules"])
    raw, net = combine(dice, fixed, Rules(kinds, rules))
    if dict(raw) != record["raw"] or dict(net) != record["net"]:
        raise ValueError("inconsistent counts")
    trace = tuple(map(_step, record["trace"]))
    return Reading(record["content"], record["rules_version"], kinds,
                   trace, dice, fixed, rules, raw, net,
                   record["outcome"], record["labels"])


class PoolError(ValueError):
    """The caller supplies the wording for the offending part and any total limit."""

    def __init__(self, part, limit=None):
        super().__init__(part)
        self.part = part
        self.limit = limit


def parse(text: str, labels: dict[str, str], limit: int, *, aliases=None) -> tuple[tuple[str, int], ...]:
    """Read count/name groups without expanding. A label may contain multiple words."""
    lookup = {name.casefold(): key for key, label in labels.items() for name in (key, label)}
    if aliases:
        lookup.update(aliases)
    words = text.split()
    if not words:
        raise PoolError(text)
    result = []
    total = i = 0
    while i < len(words):
        count = words[i]
        if not count.isdecimal() or i + 1 == len(words):
            raise PoolError(count)
        start = i + 1
        i = start
        while i < len(words) and not words[i].isdecimal():
            i += 1
        name = " ".join(words[start:i])
        key = lookup.get(name.casefold())
        if key is None:
            raise PoolError(name or words[start])
        if len(count) > len(str(limit)) or total + int(count) > limit:
            raise PoolError(f"{count} {name}", limit)
        if int(count) == 0:
            raise PoolError(count)
        total += int(count)
        result.append((key, int(count)))
    return tuple(result)


def pool_lines(dice, labels, symbols, blank):
    """Yield each supplied die's label, face and reason in the given order."""
    for die in dice:
        face = " + ".join(f"{n} {symbols[k]}" for k, n in die.symbols) or blank
        yield f"{labels[die.kind]} · {face} · {die.why}"


def net_line(counts, labels):
    """Each requested key has a positive and a negative label, possibly identical."""
    parts = []
    for key, (positive, negative) in labels.items():
        n = counts.get(key, 0)
        parts.append(f"{abs(n)} {negative if n < 0 else positive}")
    return " · ".join(parts)
