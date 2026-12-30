"""Interpret journal inputs without consulting the current sheet."""
from __future__ import annotations

from dataclasses import dataclass, fields, replace
import json

from engine.table import shown_ids
from engine.table.records import Comparison, Display, ReportReading, Result, Test, Throw
from engine.table.results import UnknownVersion, Unreadable, readable, reveal_address, visible
from engine.text.i18n import render
from engine.text.limits import fit
from engine.text.post_text import escape_markdown

from imbot import attack_records, attack_text, care, combatants, corruption, effects, influence, standing, superiority, talents
from imbot.changes import payment_text
from imbot.extended import roll_line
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
    personal: dict | None = None
    automatic: int = 0  # SL an attack or answer gets by itself; a reroll keeps it

    location: str = ""
    notes: tuple = ()
    added: int = 0
    bonus: int = 0
    effects: tuple = ()
    used: tuple = ()

    def reading(self):
        inputs, limits = effects.modified(self.inputs, self.effects, self.used) if self.effects else (self.inputs, None)
        value = evaluate(inputs, self.thrown, chosen=self.choice, kept=self.kept, limits=limits or None,
                        typed=self.typed + self.added + self.bonus, bought=self.bought, profile=self.profile)
        return replace(value, location=self.location) if self.location else value

    def apply(self, entry):
        if entry.kind == "adjust":
            if set(entry.record) == {"location"} and self.choice is not None:
                self.location = entry.record["location"]
            elif set(entry.record) == {"superiority"}:
                value = entry.record["superiority"]
                if self.bonus or type(value) is not int or not 0 < value <= 999999999:
                    raise Unreadable(entry.version)
                self.bonus = value
            elif entry.record == {"restore": True}:
                if not self.personal or not self.personal.get("proxy") or "contribution" not in self.personal:
                    raise Unreadable(entry.version)
                self.automatic += self.personal["contribution"]
                self.typed += self.personal["contribution"]
                self.personal = None
            elif entry.record == {"buy": 1}:
                self.bought += 1
            elif set(entry.record) == {"talent"} and type(entry.record["talent"]) is int:
                self.added += self.notes[entry.record["talent"]]["sl"]
            elif set(entry.record) == {"effect"}:
                index = entry.record["effect"]
                if (type(index) is not int or index < 0 or index in self.used
                        or not effects.optional(self.effects[index])):
                    raise Unreadable(entry.version)
                self.used += (index,)
                self.kept = False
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
            self.typed, self.bought = self.automatic, 0
        self.location = ""
        self.kept = False
        if entry.source == "chosen":
            self.choice = entry.chosen
            self.thrown = self.latest_throw = None
        elif entry.source == "thrown":
            # An attack's first reading also holds the dice it rolled for its settling write, after its own two
            # (imbot/attack_changes.py::after_reading); any other reading holds its own throw alone.
            attack = entry.version == 1 and isinstance(entry.record, dict) and "attack" in entry.record
            if not entry.throws or (len(entry.throws) > 1 and not attack):
                raise Unreadable(entry.version)
            dice = entry.throws[0]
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
                or set(first) - {"inputs", "typed", "profile", "character", "session_event", "attack", "answer", "talents",
                                 "effects", "care", "due", "encounter", "standing"}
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
        side = first.get("attack") or first.get("answer") or {}
        automatic = side.get("auto_sl", 0) if isinstance(side, dict) else 0
        if type(automatic) is not int:
            raise Unreadable(test.id)
        automatic += standing.delta(first)
        notes = tuple(first.get("talents", ()))
        state = State(inputs, first["typed"], profile, automatic=automatic + talents.automatic(notes), notes=notes)
        state.personal = first.get("standing")
        state.effects = tuple(first.get("effects", ()))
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
        if "inputs" not in record.history[0].record and isinstance(record.history[0].record.get("answer"), dict):
            return attack_text.answer_result(record)  # an answer that made no test
        try:
            detail = reconstruct(record).reading()
        except ValueError as exc:
            raise Unreadable(record.id) from exc
        passed = detail.final.passed
        return Result(record.id, record.version, passed, content().band_name(detail.final), not passed, (), detail)
    found = attack_records.of_contest(tx, record.id)
    if found is not None:
        winner = by = margin = None
        if sides[1] is not None:
            winner, by, margin = attack_text.verdict(found.record, sides, found.kind)
        promised = tuple(k for k, side in zip(("first", "second"), sides)
                         if side and getattr(side.detail, "chosen", None) is not None)
        return Comparison(record.id, record.state, record.version, record.until, sides, promised, winner, by, margin)
    promised = tuple(k for k, side in zip(("first", "second"), sides) if side and side.detail.chosen is not None)
    winner = by = margin = None
    if sides[1] is not None:
        winner, by, margin = compare(sides[0].detail, sides[1].detail, promised, sides[0].detail.profile)
    return Comparison(record.id, record.state, record.version, record.until, sides, promised, winner, by, margin)


def report_reading(tx, test, result, viewer):
    # Both versions of _side show the current percentile. An attack also stores
    # draws for a later resolution, which are never part of that reading.
    d = result.detail
    if isinstance(d, attack_text.Answered):
        return None
    dice = (Throw(100, (d.thrown,)),) if d.thrown is not None else ()
    return ReportReading(dice, d.final.passed)


def _number(n):
    return f"{n%100:02d}" if n != 100 else "00 (100)"


def _reading(d):
    why = d.read
    if why == "reversed" and d.chosen is not None:
        return render("read_selection", choice=_number(d.chosen), number=_number(d.number))
    if why == "reversed":
        why = "lower" if d.inputs.advantage > d.inputs.disadvantage else "higher"
    return render("read_"+why, dice=_number(d.thrown) if d.thrown else "", number=_number(d.number))


def _resolution(tx, test, viewer, place):
    task = test.history[0].record.get("due")
    if not task:
        return []
    row = tx.execute("SELECT lines FROM events WHERE request=(SELECT request FROM tests WHERE test_id=?) "
                     "AND kind='condition'", (test.id,)).fetchone()
    if not row:
        return []
    changes = json.loads(row[0])
    change = render("care_"+changes[-1]["new"])
    allowed = effects.readable(tx, test.character, test.campaign, viewer, place)
    if allowed:
        change += " " + ", ".join(escape_markdown(l["asked"]) for l in changes if l["key"] == "condition")
    return [render("care_outcome", reason=task["label"] if allowed else render("state_hidden"), change=change)]


def _side(tx, test, result, full, viewer, place):
    visible = combatants.may_see_numbers(tx, test.character, viewer, place)
    if isinstance(result.detail, attack_text.Answered):
        label = escape_markdown(test.label) if visible else result.word
        return [render("roll_title_bare", id=test.shown, roller=test.roller, character="", name=label, value="—"),
                attack_text.answer_line(test, visible=visible)]
    d = result.detail
    i = d.inputs
    name = test.history[0].record.get("character")
    owner = escape_markdown(name) if name else f"#{test.character}" if test.character else ""
    if not visible:
        lines = [render("card_roll", id=test.shown, name=escape_markdown(test.label), character=owner, roller=test.roller)]
        record = test.history[0].record
        if "attack" in record:
            lines.extend(attack_text.summary(record["attack"], visible=False))
        elif "answer" in record:
            lines.append(attack_text.answer_line(test, visible=False))
        lines.extend((_reading(d), f"**{d.final} SL · {render('card_pass' if d.final.passed else 'card_fail')}**"))
        if test.subject.startswith("card:") and "attack" not in record and "answer" not in record:
            lines.append(render("npc_manual"))
        return lines + _resolution(tx, test, viewer, place)
    bonus = superiority.used(test) or 0
    total = render("roll_result", base=str(d.base), typed=d.typed - bonus, bought=d.bought,
                   final=str(d.final), word=result.word)
    notes = test.history[0].record.get("talents", ())
    # A private resistance reminder alone must not change the channel's result line.
    if notes and (any(n["sl"] or n["auto"] for n in notes) or not corruption.is_test(tx, test.id)):
        state = reconstruct(test)
        total = render("talent_result", base=str(d.base), typed=state.typed - state.automatic,
                       auto=state.automatic, applied=state.added, bought=d.bought, final=str(d.final), word=result.word)
    personal = standing.current(test)
    if personal:
        state = reconstruct(test)
        total = render("standing_result", base=str(d.base), typed=state.typed - state.automatic,
                       auto=state.automatic - personal["delta"], talent=state.added, delta=personal["delta"],
                       bought=d.bought, final=str(d.final), word=result.word)
    forced_failure = d.limits and d.limits.get("fail")
    if forced_failure:
        total = f"**{d.final} SL · {result.word}**"
    lines = [render("roll_title" if owner else "roll_title_bare", id=test.shown, roller=test.roller, character=owner,
                    name=escape_markdown(test.label), value=i.value),
             render("roll_target", target=d.target, value=i.value, difficulty=i.difficulty_name,
                    mod=i.difficulty, other=i.modifier, a=i.advantage, b=i.disadvantage, spare=d.spare*10),
             _reading(d), total]
    if bonus:
        lines.insert(-1, render("sup_bonus", amount=bonus))
    if personal:
        lines.insert(3, standing.line(personal, can_ask=test.campaign and test.visibility == "public"))
    if d.band and not forced_failure and (d.base.passed != (d.number <= d.target) or
                   d.final != adjustments(d.base, d.number, d.typed, d.bought, d.profile | {"R1": False})):
        prefix = "automatic_" if d.profile["R1"] else "initial_"
        lines.append(render(prefix+d.band))
    if d.fumble:
        lines.append(render("roll_auto"))
    if d.double:
        lines.append(render("roll_double"))
        if d.combat_word:
            # An attack's answer is a defence, whatever kind of test the skill makes.
            kind = "defence" if "answer" in test.history[0].record else i.kind
            lines.append(render("roll_"+kind, result=render("remark_"+d.combat_word)))
    if i.no_spend:
        lines.append(render("roll_locked"))
    if task := roll_line(tx, test.id, test.version, d.final):
        lines.append(task)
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
    record = test.history[0].record
    if "attack" in record:
        lines[1:1] = attack_text.summary(record["attack"])
    elif "answer" in record:
        lines.insert(1, attack_text.answer_line(test))
    if "attack" in record or "answer" in record:
        lines += attack_text.fumbles_of(tx, test, d)
    if info := record.get("care"):
        lines.append(care.offer(info, result))
        if result.passed:
            lines.append(render("care_applied" if result.closed else "care_ready" if info["wound"] else "care_limit"))
    return [*lines, *_resolution(tx, test, viewer, place), *paid]


def _footer(histories):
    if len(histories) == 2:
        return render("paired_rolls", first=histories[0].shown, second=histories[1].shown)
    return render("roll_footer", id=histories[0].shown)


def _unknown(tx, histories, viewer, place, size):
    if size == "line":
        return Display(render("im_title"), 0, (render("roll_unknown_short"),), (), _footer(histories))
    lines = [render("roll_unavailable")]
    for test in histories:
        if test.visibility == "concealed" and reveal_address(tx, test.id):
            lines.append(render("secret_final"))
        lines.append(f"#{test.shown} · {escape_markdown(test.label)}")
        full = size == "full" and place == "private" and viewer.user == test.roller
        visible = combatants.may_see_numbers(tx, test.character, viewer, place)
        # A rereading still uses the most recent physical or selected result.
        latest = max((e.version for e in test.history if e.throws or e.chosen is not None), default=0)
        current = {}
        for entry in test.history:
            if full or entry.version == latest:
                # An attack's first reading also holds the dice of its result: those are nobody's to see here.
                kept = entry.throws[:1] if entry.version == 1 and isinstance(entry.record, dict) and \
                    "attack" in entry.record else entry.throws
                faces = [str(face) for throw in kept for face in throw.faces]
                if faces:
                    lines.append(render("read_dice", dice=" / ".join(faces)))
                if entry.chosen is not None:
                    lines.append(render("read_chosen", number=entry.chosen))
            data = entry.record
            if not visible or not isinstance(data, dict):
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
    if (not histories and position.about.kind == "test" and not readable(tx, position.about.id, viewer.user, place)
            or not visible(histories, viewer.user, place, tx=tx)):
        return Display(render("jr_missing"), 0, (), (), "")
    if not histories:
        number = position.about.id
        if position.about.kind == "test":
            number = shown_ids.shown(tx, number)
        return Display(render("jr_unknown"), 0, (), (), f"#{number}")
    if not position.reads:
        return _unknown(tx, histories, viewer, place, size)
    sides = match.sides if match else (position.result,)
    notes = []
    if size == "line":
        test = position.test or histories[0]
        side = next(s for s in sides if s and s.test == test.id)
        final = "" if isinstance(side.detail, attack_text.Answered) else f"{side.detail.final} "
        lines = [f"{escape_markdown(test.label)} · {final}{side.word}"]
    else:
        lines = []
        for test, side in zip(histories, sides):
            if test.visibility == "concealed":
                lines.append(render("secret_heading", campaign=test.campaign, sheet=test.character))
                if reveal_address(tx, test.id):
                    lines.append(render("secret_final"))
            full = size == "full" and place == "private" and viewer.user == test.roller
            lines.extend(_side(tx, test, side, full, viewer, place))
            if "attack" in test.history[0].record or "answer" in test.history[0].record:
                from engine.table import recovery
                event = recovery.abandoned(tx, test.character, "fumble", test.id)
                if why := recovery.retirement_reason(tx, event):
                    lines.append(render("attack_fumble_" + why))
            if test.visibility != "concealed" and combatants.may_see_numbers(tx, test.character, viewer, place):
                private = effects.readable(tx, test.character, test.campaign, viewer, place)
                if private:
                    saved = corruption.reminders(tx, test.id)
                    hooks = test.history[0].record.get("talents", ())
                    notes.extend(talents.reminders(test, corruption.named(hooks, saved)))
                    if saved["rows"]:
                        notes.append(corruption.reminder(saved["rows"]))
                elif not corruption.is_test(tx, test.id):
                    notes.extend(talents.reminders(test))
            if test.visibility != "concealed" or place == "private":
                notes.extend(effects.reminders(tx, test, viewer, place))
        attack = attack_records.of_test(tx, histories[0].id)
        if content().superiority:
            lines.extend(superiority.notes(tx, histories, sides, attack, viewer, place))
        if attack is not None:
            reading, answer = attack_records.readings(position)
            return Display(render("im_title"), 0x936C32, tuple(lines), (), _footer(histories), attack_text.sections(
                tx, attack, histories[0], reading, answer, match, viewer, post=position.post, place=place),
                notes=tuple(notes))
        if match:
            if match.state == "open":
                lines.append(render("contest_open", id=match.contest, until=match.until))
            elif match.state == "expired":
                lines.append(render("contest_expired"))
            for side in match.promised if match.state != "expired" else ():
                lines.append(render("contest_promised", id=histories[int(side == "second")].shown))
            if len(match.promised) == 2:
                lines.append(render("contest_cancel"))
            if match.winner == "gm":
                lines.append(render("contest_draw"))
            elif match.winner:
                lines.append(render("contest_winner", id=histories[int(match.winner == "second")].shown,
                                    why=render("contest_"+match.by), margin=match.margin))
    notice = ""
    if place == "channel" and position.post:
        notice = influence.post(tx, next(t for t in histories if t.id == position.post))
    return Display(render("im_title"), 0x936C32, tuple(lines), (), _footer(histories),
                   content=notice or None, notes=tuple(notes))
