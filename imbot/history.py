"""Interpret journal inputs without consulting the current sheet."""
from __future__ import annotations

from dataclasses import dataclass, fields
import json

from engine.table.records import Comparison, Display, Result, Test
from engine.table.results import UnknownVersion, Unreadable
from engine.text.i18n import render
from engine.text.limits import fit
from engine.text.post_text import escape_markdown

from imbot.changes import payment_text
from imbot.content import content
from imbot.rules import ORIGINAL, VERSION, Inputs, adjustments, compare, evaluate, may_replace_choice, percentile


@dataclass
class State:
    inputs: Inputs
    typed: int
    profile: dict
    bought: int = 0
    thrown: int | None = None
    choice: int | None = None
    latest_throw: int | None = None
    kept: bool = False

    def reading(self):
        return evaluate(self.inputs, self.thrown, chosen=self.choice, kept=self.kept,
                        typed=self.typed, bought=self.bought, profile=self.profile)

    def apply(self, entry):
        if entry.kind == "adjust":
            if entry.record == {"buy": 1}:
                self.bought += 1
            elif set(entry.record) == {"typed"} and type(entry.record["typed"]) is int:
                self.typed = entry.record["typed"]
            else:
                raise Unreadable(entry.version)
            return
        if entry.source == "same":
            if self.choice is not None or entry.rereads != self.latest_throw:
                raise Unreadable(entry.version)
            if entry.record != {"keep": not self.kept}:
                raise Unreadable(entry.version)
            self.kept = not self.kept
            return
        if entry.version > 1 and not self.profile["R14"]:
            self.typed = self.bought = 0
        self.kept = False
        if entry.source == "chosen":
            self.choice = entry.chosen
            self.thrown = self.latest_throw = None
        elif entry.source == "thrown":
            dice, = entry.throws
            if dice.sides != 10 or len(dice.faces) != 2 or any(type(f) is not int or not 1 <= f <= 10 for f in dice.faces):
                raise Unreadable(entry.version)
            self.choice = None
            self.thrown = percentile(*dice.faces)
            self.latest_throw = entry.version
        else:
            raise Unreadable(entry.version)


def reconstruct(test, history=None):
    try:
        first = test.history[0].record
        inputs = Inputs(**first["inputs"])
        if (test.rules_version != VERSION or type(first["typed"]) is not int
                or set(first) - {"inputs", "typed", "profile", "character", "session_event"}
                or set(first["inputs"]) != {f.name for f in fields(Inputs)}
                or not isinstance(inputs.difficulty_name, str)
                or any(type(v) is not int for v in (inputs.value, inputs.difficulty, inputs.modifier,
                                                    inputs.advantage, inputs.disadvantage))
                or min(inputs.advantage, inputs.disadvantage) < 0 or type(inputs.no_spend) is not bool
                or inputs.kind not in ("ordinary", "attack", "manifesting")):
            raise Unreadable(test.id)
        stored = first.get("profile", {})
        if not isinstance(stored, dict):
            raise Unreadable(test.id)
        profile = ORIGINAL | stored
        for key, default in ORIGINAL.items():
            types = (int, type(None)) if default is None else (type(default),)
            if type(profile[key]) not in types:
                raise Unreadable(test.id)
        state = State(inputs, first["typed"], profile)
        for version, entry in enumerate(test.history, 1):
            if (entry.version != version or (version == 1 and entry.source not in ("thrown", "chosen"))
                    or (version > 1 and entry.source in ("thrown", "chosen")
                        and (entry.record != {} or not may_replace_choice(state.choice, profile)))):
                raise Unreadable(test.id)
            state.apply(entry)
            if history is not None:
                history.append(state.reading())
        return state
    except (TypeError, KeyError, ValueError, IndexError) as exc:
        raise Unreadable(test.id) from exc


def read_result(tx, record, now, sides):
    if isinstance(record, Test):
        if record.rules_version != VERSION:
            raise UnknownVersion(record)
        try:
            detail = reconstruct(record).reading()
        except ValueError as exc:
            raise Unreadable(record.id) from exc
        passed = detail.final.passed
        return Result(record.id, record.version, passed, content().band_name(detail.final), not passed, (), detail)
    promised = tuple(k for k, side in zip(("first", "second"), sides) if side and side.detail.chosen is not None)
    winner = by = margin = None
    if sides[1] is not None:
        winner, by, margin = compare(sides[0].detail, sides[1].detail, promised, sides[0].detail.profile)
    return Comparison(record.id, record.state, record.version, record.until, sides, promised, winner, by, margin)


def _number(n):
    return f"{n%100:02d}" if n != 100 else "00 (100)"


def _reading(d):
    why = d.read
    if why == "reversed" and d.chosen is not None:
        return render("read_selection", choice=_number(d.chosen), number=_number(d.number))
    if why == "reversed":
        why = "lower" if d.inputs.advantage > d.inputs.disadvantage else "higher"
    return render("read_"+why, dice=_number(d.thrown) if d.thrown else "", number=_number(d.number))


def _side(tx, test, result, full):
    d = result.detail
    i = d.inputs
    name = test.history[0].record.get("character")
    owner = escape_markdown(name) if name else f"#{test.character}" if test.character else ""
    lines = [render("roll_title" if owner else "roll_title_bare", id=test.id, roller=test.roller, character=owner,
                    name=escape_markdown(test.label), value=i.value),
             render("roll_target", target=d.target, value=i.value, difficulty=i.difficulty_name,
                    mod=i.difficulty, other=i.modifier, a=i.advantage, b=i.disadvantage, spare=d.spare*10),
             _reading(d),
             render("roll_result", base=str(d.base), typed=d.typed, bought=d.bought,
                    final=str(d.final), word=result.word)]
    if d.band and (d.base.passed != (d.number <= d.target) or
                   d.final != adjustments(d.base, d.number, d.typed, d.bought, d.profile | {"R1": False})):
        prefix = "automatic_" if d.profile["R1"] else "initial_"
        lines.append(render(prefix+d.band))
    if d.fumble:
        lines.append(render("roll_auto"))
    if d.double:
        lines.append(render("roll_double"))
        if d.combat_word:
            lines.append(render("roll_"+i.kind, result=render("remark_"+d.combat_word)))
    if i.no_spend:
        lines.append(render("roll_locked"))
    paid = [payment_text(json.loads(row[0])) for row in tx.execute(
        "SELECT pays FROM events WHERE paid_test_id=? ORDER BY event_id", (test.id,))]
    if full and len(test.history) > 1:
        history = []
        reconstruct(test, history)
        prior = [f"v{v} {_reading(d)} → {d.final}" for v, d in enumerate(history[:-1], 1)]
        lines.extend(prior[-10:])
        if len(prior) > 10:
            lines.append(render("roll_omitted", count=len(prior)-10))
    if sum(map(len, paid)) > 650:
        # Preserve the count and price for each kind even on a very long ledger.
        paid = [f"{paid.count(line)} × {line}" for line in dict.fromkeys(paid)]
    return [*lines, *paid]


def _footer(histories):
    if len(histories) == 2:
        return render("paired_rolls", first=histories[0].id, second=histories[1].id)
    return render("roll_footer", id=histories[0].id)


def _unknown(histories, viewer, place, size):
    if size == "line":
        return Display(render("im_title"), 0, (render("roll_unknown_short"),), (), _footer(histories))
    lines = [render("roll_unavailable")]
    for test in histories:
        lines.append(f"#{test.id} · {escape_markdown(test.label)}")
        full = size == "full" and place == "private" and viewer.user == test.roller
        # A rereading still uses the most recent physical or selected result.
        latest = max((e.version for e in test.history if e.throws or e.chosen is not None), default=0)
        current = {}
        for entry in test.history:
            if full or entry.version == latest:
                faces = [str(face) for throw in entry.throws for face in throw.faces]
                if faces:
                    lines.append(render("read_dice", dice=" / ".join(faces)))
                if entry.chosen is not None:
                    lines.append(render("read_chosen", number=entry.chosen))
            data = entry.record
            if not isinstance(data, dict):
                continue
            if "keep" in data and (full or entry.version >= latest):
                current["order"] = render("offer_keep" if data["keep"] else "offer_reverse")
            if "typed" in data:
                current["added"] = f"{render('opt_added')} {data['typed']}"
            if "buy" in data:
                lines.append(render("effect_add"))
            if full:
                lines.extend(current.values())
                current.clear()
            inputs = data.get("inputs")
            if isinstance(inputs, dict):
                if "value" in inputs:
                    lines.append(f"{render('field_rating')} {inputs['value']}")
                if "difficulty_name" in inputs:
                    lines.append(escape_markdown(str(inputs["difficulty_name"])))
                for key in ("difficulty", "modifier", "advantage", "disadvantage"):
                    if key in inputs:
                        lines.append(f"{render('opt_'+key)} {inputs[key]}")
                if inputs.get("no_spend"):
                    lines.append(render("roll_locked"))
                if inputs.get("kind") in ("attack", "manifesting", "ordinary"):
                    lines.append(render("kind_"+inputs["kind"]))
        lines.extend(current.values())
    return Display(render("im_title"), 0, (fit("\n".join(lines), 4000),), (), _footer(histories))


def show_result(tx, position, viewer, place, size):
    histories, match = position.histories, position.comparison
    if not histories:
        return Display(render("jr_unknown"), 0, (), (), f"#{position.about.id}")
    if not position.reads:
        return _unknown(histories, viewer, place, size)
    sides = match.sides if match else (position.result,)
    if size == "line":
        test = position.test or histories[0]
        side = next(s for s in sides if s and s.test == test.id)
        lines = [f"{escape_markdown(test.label)} · {side.detail.final} {side.word}"]
    else:
        lines = []
        for test, side in zip(histories, sides):
            lines.extend(_side(tx, test, side, size == "full" and place == "private" and viewer.user == test.roller))
        if match:
            if match.state == "open":
                lines.append(render("contest_open", id=match.contest, until=match.until))
            elif match.state == "expired":
                lines.append(render("contest_expired"))
            for side in match.promised if match.state != "expired" else ():
                lines.append(render("contest_promised", id=histories[int(side == "second")].id))
            if len(match.promised) == 2:
                lines.append(render("contest_cancel"))
            if match.winner == "gm":
                lines.append(render("contest_draw"))
            elif match.winner:
                lines.append(render("contest_winner", id=histories[int(match.winner == "second")].id,
                                    why=render("contest_"+match.by), margin=match.margin))
    return Display(render("im_title"), 0x936C32, tuple(lines), (), _footer(histories))
