"""Damage, healing, Critical Wounds, conditions and Fumbles. Only the caller owns the transaction.

The bot does the arithmetic and the bookkeeping. What the book leaves to the GM is shown, not decided.
"""
from __future__ import annotations

import re

from engine.table.journal import Line
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot.content import content
from imbot.payments import revise
from imbot.sheet import (
    CONDITION, CRITICAL, FACTS, condition_label, conditions, criticals, derived, fact_text, grade_label,
    missing_scores, wound_facts,
)
from imbot.subjects import find_name
from imbot.wounds import gain, heal, severity, suffer

AMOUNT_LIMIT = 1000
EVENTS = ("damage", "critical", "heal", "treated", "removed", "condition", "row_edit", "fumble")


def _done(call, row=None):
    return Outcome("done", redraw=(f"sheet:{call.character}",) + ((f"row:{row}",) if row else ()))


def _refuse(code, **params):
    return Outcome("refused", Msg(code, **params))


def unsaved(code, **params):
    """A form's refusal in words a command or a button shares, ended as every form refusal is."""
    return Outcome("refused", Msg("form_unsaved", reason=Msg(code, **params)))


def _wounds(tx, character):
    return tx.execute("SELECT wounds FROM im_sheets WHERE character_id=?", (character,)).fetchone()[0]


def _amount(data, key="amount", low=0):
    value = data.get(key)
    return value if type(value) is int and low <= value <= AMOUNT_LIMIT else None


def _location(call):
    """A d10 on the Hit Location table, when the attack did not fix the place (pp. 211, 215 margin)."""
    face, = call.dice(1, 10)
    return content().location_for(face), (Line("location_roll", None, face),)


def _cause():
    return re.compile(re.escape(render("critical_source", id="0")).replace("0", r"(\d+)") + r"(?!\d)")


def causes(source):
    """The Critical Wounds a condition's source names."""
    return {int(number) for number in _cause().findall(source)}


def renumber(source, mapping):
    """On a copied sheet the source names the copy's own rows."""
    return _cause().sub(lambda found: render("critical_source", id=mapping.get(int(found[1]), found[1])), source)


def _join(old, new):
    """Keep every different text, in the order it came."""
    if not old or not new or f"; {new}; " in f"; {old}; ":
        return old or new
    return f"{old}; {new}"


def _terms(name, old, source, until):
    """Source and duration after gaining a condition again: nothing already known is lost.

    A condition lasts as its cause says (p. 356). Different durations are all kept and the
    GM decides, so the third value names them when there is now more than one.
    """
    if not source and not until:
        return *old, None
    usual = content().conditions[name]["until"]
    before, now = old[1] or usual, until or usual
    joined = _join(before, now)
    return _join(old[0], source), (old[1] if joined == before else joined), (joined if joined != before else None)


def _apply_condition(tx, character, name, grade, source, until, *, least=None):
    """Gain a condition: set a step, or take the next one (p. 356, W25). Returns (row, History lines).

    A Critical Wound that gives a step gains the condition again, and reaches at least that step.
    """
    steps = len(content().conditions[name]["steps"])
    found = tx.execute("SELECT condition_id, grade, source, until FROM im_conditions WHERE character_id=? AND name=?",
                       (character, name)).fetchone()
    old = found[1] if found else None
    new = gain(old, steps) if grade is None else grade
    if least is not None:
        new = max(new, least) if old is not None else least
    if found:
        row = found[0]
        source, until, several = _terms(name, tuple(found[2:]), source, until)
        tx.execute("UPDATE im_conditions SET grade=?, source=?, until=?, load = CASE load WHEN 1 THEN 2 ELSE load END WHERE condition_id=?",
                   (new, source, until, row))
        lines = [Line("condition", old, new, name, row)]
        return row, lines + ([Line("durations", None, several, name, row)] if several else [])
    row = tx.execute("INSERT INTO im_conditions(character_id,name,grade,source,until) VALUES (?,?,?,?,?)",
                     (character, name, new, source, until)).lastrowid
    return row, [Line("condition", None, new, name, row)]


def _unchanged(tx, character, name, grade, source, until):
    """The condition's label when setting this step changes nothing on the sheet: the step, its source and duration
    stay, and the load holds no part of it (taking it by hand while the load holds it does change what stays)."""
    found = tx.execute("SELECT grade, source, until, load FROM im_conditions WHERE character_id=? AND name=?",
                       (character, name)).fetchone()
    if found is None or grade != found[0] or found[3] == 1:
        return None
    if _terms(name, tuple(found[1:3]), source, until) != (found[1], found[2], None):
        return None
    return condition_label(name, grade)


def _critical(call, location, excess):
    """Roll the Severity, find the row for the location, record it untreated (pp. 214–215, 358–361)."""
    face, = call.dice(1, 10)
    level = severity(face, excess)
    table = content().hit_locations[location]["table"]
    entry = content().critical_for(table, level)
    row = call.tx.execute("INSERT INTO im_critical_wounds(character_id,location,severity,entry) VALUES (?,?,?,?)",
                          (call.character, location, level, entry["id"])).lastrowid
    lines = [Line("severity_roll", None, face, excess),
             Line("critical", None, entry["id"], level, row), Line("location", None, location, row=row)]
    source = render("critical_source", id=row)
    for given in entry["conditions"]:
        lines += _apply_condition(call.tx, call.character, given["name"], None, source, given["until"],
                                  least=given["grade"])[1]
    return row, lines


def _further(tx, character, location):
    """Untreated Critical Wounds that say what further Damage there does (pp. 359, 361).

    Without a location, every one of them: the GM knows where the blow fell.
    """
    return [row for row in criticals(tx, character)
            if content().critical_wounds[row["entry"]]["further"] and not row["treated"]
            and location in (None, row["location"])]


def _place(row, entry, location):
    """What History needs to name a Critical Wound after the row has changed or gone."""
    return Line("about", None, entry, location, row)


def _remaining(tx, character, row, entry):
    """Conditions this wound gave that are still on the sheet. Treatment may have ended them (p. 219).

    A condition whose source names only other wounds is theirs. One without a wound in its
    source counts if this wound's entry gives it.
    """
    given = {g["name"] for g in content().critical_wounds[entry]["conditions"]}
    still = {r["critical_id"] for r in criticals(tx, character) if not r["treated"]
             and content().critical_wounds[r["entry"]]["needs_treatment"]}
    out = []
    for cid, name, grade, source, *_ in conditions(tx, character):
        if row in causes(source) or (name in given and not causes(source)):
            out.append(Line("remains", source, grade, name, cid))
            others = sorted((causes(source) - {row}) & still)
            if others:  # another untreated wound still gives it: the treatment did not end it
                out.append(Line("also_from", None, ", ".join(map(str, others)), name, cid))
    return out


def _record(call, kind, lines, rows=(), *, facts=True):
    if facts:
        lines = [*lines, *wound_facts(call.tx, call.character)[3]]
    event = call.journal.event(kind, call.character, lines=tuple(lines))
    for row in rows:
        call.tx.execute("UPDATE im_critical_wounds SET event_id=? WHERE critical_id=?", (event, row))
    revise(call.tx, call.character)
    return event


def damage(call, data):
    amount = _amount(data)
    if amount is None:
        return _refuse("wound_amount", limit=AMOUNT_LIMIT)
    if not amount and not data.get("critical"):
        return _refuse("wound_none")
    tx, character = call.tx, call.character
    typed = data.get("location")
    location = find_name(content().hit_locations, str(typed)) if typed else None
    if typed and not location:
        return _refuse("wound_location")
    old, highest = _wounds(tx, character), derived(tx, character)["maximum"]
    if highest is None:
        # Whether this brings a Critical Wound cannot be known, so do not record half of it.
        return _refuse("wound_unknown", which=missing_scores(tx, character, ("strength", "toughness", "willpower")))
    hit = suffer(old, highest, amount, critical_hit=bool(data.get("critical")))
    lines = [Line("settled", old, highest)] if old > highest else []
    lines.append(Line("wounds", min(old, highest), hit.wounds, amount))
    lines.append(Line("maximum", None, highest))
    if hit.excess:
        lines.append(Line("excess", None, hit.excess))
    rows, present = (), conditions(tx, character)  # before this hit's own Critical Wound adds any
    if hit.critical and not location:
        location, rolled = _location(call)
        lines += rolled
    further = _further(tx, character, location) if amount else []
    if further and location:
        # The wound there says what this Damage does. An ordinary Severity Roll would be wrong.
        lines += [Line("further", None, row["entry"], row["location"], row["critical_id"]) for row in further]
    elif hit.critical:
        row, more = _critical(call, location, hit.excess)
        lines += more
        rows = (row,)
    lines += [Line("further_if", None, row["entry"], row["location"], row["critical_id"]) for row in further
              if not location]
    if hit.excess:
        # p. 356: some conditions change once they have pushed someone past the maximum. The cause is the GM's to say.
        lines += [Line("cause", None, name, row=cid) for cid, name, *_ in present
                  if content().conditions[name]["at_maximum"]]
    tx.execute("UPDATE im_sheets SET wounds=? WHERE character_id=?", (hit.wounds, character))
    _record(call, "damage", lines, rows)
    return _done(call, rows[0] if rows else None)


def critical(call, data):
    added = _amount(data, "add")
    if added is None:
        return _refuse("wound_amount", limit=AMOUNT_LIMIT)
    typed, rolled = data.get("location"), ()
    location = find_name(content().hit_locations, str(typed)) if typed else None
    if typed and not location:
        return _refuse("wound_location")
    if not location:
        location, rolled = _location(call)
    further = _further(call.tx, call.character, location)
    row, lines = _critical(call, location, added)
    # The table already rolled this one. Another wound there may say what Damage to that place does instead.
    lines = [*rolled, *lines, *(Line("further_here", None, r["entry"], r["location"], r["critical_id"]) for r in further)]
    _record(call, "critical", lines, (row,))
    return _done(call, row)


def healing(call, data):
    amount = _amount(data, low=1)
    if amount is None:
        return _refuse("wound_amount", limit=AMOUNT_LIMIT)
    old, highest = _wounds(call.tx, call.character), derived(call.tx, call.character)["maximum"]
    if not old:
        return _refuse("wound_none")
    counted = old if highest is None else min(old, highest)
    if highest is not None and old >= highest and not call.confirmed:
        # p. 356: such a condition can bar healing until it is treated, if it was the cause. Only the GM knows.
        barred = [(condition_label(name, grade), content().conditions[name]["at_maximum"])
                  for _, name, grade, *_ in conditions(call.tx, call.character)
                  if content().conditions[name]["at_maximum"]]
        if barred:
            text = render("wound_heal_ask_if", name=_name(call.tx, call.character),
                          conditions=escape_markdown(", ".join(label for label, _ in barred)),
                          note=escape_markdown(" ".join(note for _, note in barred)), amount=amount)
            return Outcome("needs", need=Need(("heal",), text, {"wounds": old, "amount": amount}))
    new = heal(counted, amount)
    call.tx.execute("UPDATE im_sheets SET wounds=? WHERE character_id=?", (new, call.character))
    settled = (Line("settled", old, highest),) if old > counted else ()
    _record(call, "heal", (*settled, Line("wounds", counted, new, amount), Line("maximum", None, highest)))
    return _done(call)


def _row(data):
    row = data.get("row")
    return row if type(row) is int and 0 < row < 2**63 else None


def _critical_row(call, data):
    row = _row(data)
    return row and call.tx.execute(
        "SELECT critical_id,entry,treated,location FROM im_critical_wounds WHERE critical_id=? AND character_id=?",
        (row, call.character)).fetchone()


def treat(call, data, treated):
    found = _critical_row(call, data)
    if not found:
        return _refuse("critical_missing")
    row, entry, was, location = found
    if not content().critical_wounds[entry]["needs_treatment"]:
        return _refuse("critical_needs_none")
    if was == treated:
        return _refuse("critical_already_treated" if treated else "critical_already_untreated")
    call.tx.execute("UPDATE im_critical_wounds SET treated=? WHERE critical_id=?", (int(treated), row))
    remains = _remaining(call.tx, call.character, row, entry) if treated else ()
    _record(call, "treated", (_place(row, entry, location), Line("treated", was, int(treated), row=row), *remains))
    return _done(call, row)


def remove(call, data):
    section = data.get("section")
    if section == "critical":
        found = _critical_row(call, data)
        if not found:
            return _refuse("critical_missing")
        row, entry, _, location = found
        if not call.confirmed:
            name = content().critical_wounds[entry]["name"]
            return Outcome("needs", need=Need(("remove",), render("critical_remove_ask", id=row,
                                                                   name=escape_markdown(name)), {"row": row}))
        call.tx.execute("DELETE FROM im_critical_wounds WHERE critical_id=?", (row,))
        _record(call, "removed", (_place(row, entry, location), Line("critical", entry, None, row=row)))
        return _done(call)
    if section == "conditions":
        found = _condition_row(call, {"row": _row(data)})
        if found and not found["load"] and not call.confirmed:  # held by the load: refused, not asked
            label = condition_label(found["name"], found["grade"])
            return Outcome("needs", need=Need(("remove",), render("condition_remove_ask", id=found[0],
                                                                   name=escape_markdown(label)), {"row": found[0]}))
        return uncondition(call, {"row": _row(data)})
    return Outcome("refused", "unavailable")


def _condition_row(call, data):
    if "row" in data:
        row = _row(data)
        return row and call.tx.execute("SELECT condition_id,name,grade,load FROM im_conditions "
                                       "WHERE condition_id=? AND character_id=?", (row, call.character)).fetchone()
    name = find_name(content().conditions, str(data.get("name", "")))
    return name and call.tx.execute("SELECT condition_id,name,grade,load FROM im_conditions "
                                    "WHERE name=? AND character_id=?", (name, call.character)).fetchone()


def _grade(name, typed):
    """A step by its label or number. None when blank, False when the condition has no such step."""
    if typed in (None, ""):
        return None
    steps = content().conditions[name]["steps"]
    text = str(typed).strip()
    if text.isdecimal() and text.isascii() and 1 <= int(text) <= len(steps):
        return int(text)
    return next((i for i, step in enumerate(steps, 1) if step["label"].casefold() == text.casefold()), False)


def _line(text, field, limit=200):
    value = "" if text is None else str(text).strip()
    if len(value) > limit or not value.isprintable():
        raise ValueError(field)
    return value


def condition(call, data):
    name = find_name(content().conditions, str(data.get("name", "")))
    if not name:
        return _refuse("condition_unknown")
    grade = _grade(name, data.get("grade"))
    if grade is False:
        return _refuse("condition_grade")
    try:
        source, until = _line(data.get("source"), "source"), _line(data.get("until"), "until")
    except ValueError:
        return _refuse("condition_text")
    same = grade is not None and _unchanged(call.tx, call.character, name, grade, source, until)
    if same:  # nothing to tell the table: said only to the one who typed it
        return _refuse("condition_unchanged", name=escape_markdown(same))
    row, lines = _apply_condition(call.tx, call.character, name, grade, source, until)
    _record(call, "condition", (*lines, _ending(call.tx, row)), facts=False)
    return _done(call, row)


def _ending(tx, row):
    """How long the condition lasts now, for the answer to adding it."""
    name, until = tx.execute("SELECT name,until FROM im_conditions WHERE condition_id=?", (row,)).fetchone()
    return Line("ending", None, until or content().conditions[name]["until"], name, row)


def gain_again(call, data):
    found = _condition_row(call, data)
    if not found:
        return _refuse("condition_missing")
    row, name, grade, _ = found
    new = gain(grade, len(content().conditions[name]["steps"]))
    call.tx.execute("UPDATE im_conditions SET grade=?, load = CASE load WHEN 1 THEN 2 ELSE load END WHERE condition_id=?", (new, row))
    _record(call, "condition", (Line("condition", grade, new, name, row),), facts=False)
    return _done(call, row)


def uncondition(call, data):
    found = _condition_row(call, data)
    if not found:
        return _refuse("condition_missing" if "row" in data else "condition_absent")
    if found["load"]:
        # p. 122: it stays until the load comes down.
        return _refuse("condition_held", name=escape_markdown(condition_label(found["name"], found["grade"])))
    row, name, grade, _ = found
    call.tx.execute("DELETE FROM im_conditions WHERE condition_id=?", (row,))
    _record(call, "condition", (Line("condition", grade, None, name, row),), facts=False)
    return _done(call)


class FormError(ValueError):
    pass


def _typed(edit):
    if edit.op == "clear":
        return ""
    if edit.op != "set" or not isinstance(edit.value, str):
        raise FormError("sheet_invalid")
    return edit.value.strip()


def _yes(text):
    word = text.casefold()
    if word in ("", "no", "n", "false", "0", render("answer_no").casefold()):
        return 0
    if word in ("yes", "y", "true", "1", render("answer_yes").casefold()):
        return 1
    raise FormError("critical_treated_word")


def critical_form(call, fields):
    """Add a Critical Wound typed by hand, or correct one. Its conditions are listed, not applied."""
    row = next(iter({e.row for e in fields.values()}))
    old = None
    if row is not None:
        old = call.tx.execute("SELECT location,severity,entry,treated,note FROM im_critical_wounds "
                              "WHERE critical_id=? AND character_id=?", (row, call.character)).fetchone()
        if not old:
            raise FormError("critical_missing")
    values = dict(zip(CRITICAL, (old[0], old[1], old[3], old[4]) if old else ("", None, 0, "")))
    for key, edit in fields.items():
        text = _typed(edit)
        if key == "cw_location":
            values[key] = find_name(content().hit_locations, text)
            if not values[key]:
                raise FormError("wound_location")
        elif key == "cw_severity":
            if not (text.isdecimal() and text.isascii() and 1 <= int(text) <= AMOUNT_LIMIT):
                raise FormError("critical_severity")
            values[key] = int(text)
        elif key == "cw_treated":
            values[key] = _yes(text)
        else:
            if len(text) > 200 or not text.isprintable():
                raise FormError("condition_text")
            values[key] = text
    if not values["cw_location"] or values["cw_severity"] is None:
        raise FormError("critical_needs")
    table = content().hit_locations[values["cw_location"]]["table"]
    entry = content().critical_for(table, values["cw_severity"])["id"]
    new = (values["cw_location"], values["cw_severity"], entry, values["cw_treated"], values["cw_note"])
    if old is None:
        row = call.tx.execute("INSERT INTO im_critical_wounds(character_id,location,severity,entry,treated,note) "
                              "VALUES (?,?,?,?,?,?)", (call.character, *new)).lastrowid
        lines = [Line("critical", None, entry, values["cw_severity"], row),
                 Line("location", None, values["cw_location"], row=row)]
        _record(call, "critical", lines + [Line("typed", None, 1, row=row)], (row,))
        return _done(call, row)
    if tuple(old) == new:
        return _done(call, row)
    call.tx.execute("UPDATE im_critical_wounds SET location=?,severity=?,entry=?,treated=?,note=? "
                    "WHERE critical_id=?", (*new, row))
    keys = ("cw_location", "cw_severity", "entry", "cw_treated", "cw_note")
    lines = [Line(k, a, b, row=row) for k, a, b in zip(keys, old, new) if a != b and k != "entry"]
    if entry != old[2]:
        # Another table row: say everything a fresh roll of it would, and leave its conditions to the player.
        lines += [Line("critical", None, entry, values["cw_severity"], row),
                  Line("location", None, values["cw_location"], row=row), Line("typed", None, 1, row=row)]
    if values["cw_treated"] and not old[3]:
        lines += _remaining(call.tx, call.character, row, entry)
    _record(call, "row_edit", lines)
    return _done(call, row)


def condition_form(call, fields):
    row = next(iter({e.row for e in fields.values()}))
    old = None
    if row is not None:
        old = call.tx.execute("SELECT name,grade,source,until FROM im_conditions "
                              "WHERE condition_id=? AND character_id=?", (row, call.character)).fetchone()
        if not old:
            raise FormError("condition_missing")
    typed = {key: _typed(edit) for key, edit in fields.items()}
    name = old[0] if old else None
    if "cn_name" in typed:
        name = find_name(content().conditions, typed["cn_name"])
        if not name:
            raise FormError("condition_unknown")
    if not name:
        raise FormError("condition_unknown")
    other = call.tx.execute("SELECT condition_id FROM im_conditions WHERE character_id=? AND name=?",
                            (call.character, name)).fetchone()
    if old and other and other[0] != row:
        raise FormError("condition_duplicate")
    if old and name != old[0] and call.tx.execute("SELECT load FROM im_conditions WHERE condition_id=?",
                                                  (row,)).fetchone()[0]:
        raise FormError("condition_held_rename")
    grade = _grade(name, typed["cn_grade"]) if "cn_grade" in typed else None
    if grade is False:
        raise FormError("condition_grade")
    texts = []
    for key, index in (("cn_source", 2), ("cn_until", 3)):
        # Joined causes may be longer than one typed line. Check only what was typed.
        if len(typed.get(key, "")) > 200 or not typed.get(key, "").isprintable():
            raise FormError("condition_text")
        texts.append(typed.get(key, old[index] if old else ""))
    if old is None:
        # Adding a condition already on the sheet is gaining it again; at the step it has, nothing changes.
        if grade is not None and _unchanged(call.tx, call.character, name, grade, *texts):
            return _done(call, other[0])
        row, lines = _apply_condition(call.tx, call.character, name, grade, *texts)
        _record(call, "condition", (*lines, _ending(call.tx, row)), facts=False)
        return _done(call, row)
    if grade is None:
        grade = old[1] if name == old[0] else 1
    grade = min(grade, len(content().conditions[name]["steps"]))
    new = (name, grade, *texts)
    if tuple(old) == new:
        return _done(call, row)
    call.tx.execute("UPDATE im_conditions SET name=?,grade=?,source=?,until=?, load = CASE load WHEN 1 THEN 2 ELSE load END WHERE condition_id=?",
                    (*new, row))
    shown = [(n, grade_label(n, g) or str(g), *rest) for n, g, *rest in (old, new)]
    lines = [Line(k, a, b, row=row) for k, a, b in zip(CONDITION, *shown) if a != b]
    _record(call, "row_edit", lines, facts=False)
    return _done(call, row)


def section_form(call, change):
    """Route a section form's edits. Every field addresses the same row, or a new one."""
    fields = {e.key: e for e in change.fields}
    form = (critical_form if fields.keys() <= set(CRITICAL)
            else condition_form if fields.keys() <= set(CONDITION) else None)
    if form is None:
        return None
    if len(fields) != len(change.fields) or len({e.row for e in change.fields}) != 1:
        return Outcome("refused", Msg("sheet_invalid"))
    try:
        return form(call, fields)
    except FormError as exc:  # sheet_invalid, a malformed submission, already says nothing was saved
        return _refuse(str(exc)) if str(exc) == "sheet_invalid" else unsaved(str(exc))


def make(call, change):
    """Wound and condition changes, or None when the change belongs elsewhere."""
    if change.fields:
        return section_form(call, change)
    data = change.data
    handlers = {
        "damage": damage, "critical": critical, "heal": healing,
        "treat": lambda call, data: treat(call, data, True),
        "untreat": lambda call, data: treat(call, data, False),
        "remove": remove, "gain": gain_again, "condition": condition, "uncondition": uncondition,
    }
    handler = handlers.get(change.kind)
    return handler(call, data) if handler else None


def fumble(call):
    """Roll the Fumble table (pp. 213, 355). The GM decides what it means in the scene."""
    face, = call.dice(1, 10)
    call.journal.event("fumble", call.character, lines=(Line("fumble", None, face),))
    return Outcome("done")


def _name(tx, character):
    """The sheet's name, with its number when the player has another of that name."""
    row = tx.execute("SELECT name, (SELECT count(*) FROM characters o WHERE o.owner=c.owner AND o.name=c.name) "
                     "FROM characters c WHERE character_id=?", (character,)).fetchone()
    if not row:
        return render("wound_sheet_gone", id=character)
    name = escape_markdown(row[0])
    return render("wound_sheet_twin", name=name, id=character) if row[1] > 1 else name


def _about(line, entry, location):
    return dict(id=line["row"], location=escape_markdown(location),
                name=escape_markdown(content().critical_wounds[entry]["name"]))


def _critical_lines(tx, line, lines, typed):
    entry = content().critical_wounds[line["new"]]
    location = next((item["new"] for item in lines if item["key"] == "location" and item["row"] == line["row"]), "")
    out = [render("critical_post", id=line["row"], location=escape_markdown(location),
                  name=escape_markdown(entry["name"]), severity=line["asked"])]
    out.append(escape_markdown(entry["effects"]))
    if entry["needs_treatment"]:
        out.append(render("critical_treatment", treatment=escape_markdown(entry["treatment"]),
                          note=content().wound_notes["treatment"]))
    elif not entry["deadly"]:
        out.append(render("critical_no_treatment"))
    if entry["further"]:
        out.append(escape_markdown(entry["further"]))
    if typed and entry["conditions"]:
        listed = ", ".join(condition_label(g["name"], g["grade"]) for g in entry["conditions"])
        out.append(render("critical_conditions_listed", conditions=escape_markdown(listed)))
    if entry["deadly"]:
        out.append(render("critical_deadly", note=content().wound_notes["deadly"]))
    return out


def _condition_line(line):
    name, old, new = line["asked"], line["old"], line["new"]
    if new is None:
        return render("condition_removed", name=escape_markdown(condition_label(name, old)))
    label = escape_markdown(condition_label(name, new))
    if old == new:
        top = new == len(content().conditions[name]["steps"])
        return render("condition_top" if top else "condition_same", name=label)  # W25: no further step
    if old is not None and new < old:
        return render("condition_lowered", name=label)
    return render("condition_gained", name=label)


def tell_event(tx, kind, owner, changes, viewer, place):
    """Lines for one wound, condition or Fumble event, from its saved lines and the content file.

    Startup checks the rows still on sheets. An old event may name an entry a newer file dropped.
    """
    try:
        return _tell_event(tx, kind, owner, changes)
    except KeyError:
        return [render("wound_event_unlisted", kind=kind)]


def _tell_event(tx, kind, owner, changes):
    if kind == "fumble":
        face = changes[0]["new"]
        row = content().fumble_for(face)
        out = [render("fumble_post", roll=face, name=escape_markdown(row["name"])), escape_markdown(row["effect"])]
        # Whose Fumble it is: the sheet named, or nobody's.
        out[0] = render("wound_whose", name=_name(tx, owner), line=out[0]) if owner else render("fumble_no_sheet",
                                                                                                 line=out[0])
        # The table takes no sheet, so nothing it gives is recorded.
        named = [name for name in content().conditions if name in row["effect"]]
        return out + ([render("fumble_conditions", which=escape_markdown(", ".join(named)))] if named else [])
    out = []
    name = _name(tx, owner)
    typed = any(item["key"] == "typed" for item in changes)
    about = next((_about(item, item["new"], item["asked"]) for item in changes if item["key"] == "about"), None)
    remains = [item for item in changes if item["key"] == "remains"]
    highest = next((item["new"] for item in changes if item["key"] == "maximum"), None)
    for line in changes:
        key = line["key"]
        if key == "wounds":
            healed = line["old"] - line["new"]
            word = "wound_taken" if kind != "heal" else "wound_healed" if healed == line["asked"] else "wound_healed_part"
            out.append(render(word, name=name, amount=line["asked"], healed=healed, old=line["old"], new=line["new"]))
            if highest is not None:  # the table sees how close the maximum is
                out[-1] += render("wound_of_maximum", maximum=highest)
        elif key == "settled":
            out.append(render("wounds_settled", name=name, wounds=line["old"], maximum=line["new"]))
        elif key == "excess":
            out.append(render("wound_excess", excess=line["new"]))
        elif key == "location_roll":
            out.append(render("wound_location_roll", roll=line["new"]))
        elif key == "severity_roll":
            out.append(render("wound_severity_roll", roll=line["new"], excess=line["asked"]))
        elif key == "critical" and line["new"] is not None:
            out += _critical_lines(tx, line, changes, typed)
        elif key == "critical":
            out.append(render("critical_removed", **about))
        elif key == "treated":
            out.append(render("critical_marked_treated" if line["new"] else "critical_marked_untreated", **about))
        elif key in ("further", "further_if", "further_here"):
            note = escape_markdown(content().critical_wounds[line["new"]]["further"])
            out.append(render("wound_"+key, note=note, **_about(line, line["new"], line["asked"])))
        elif key == "cause":
            out.append(render("wound_cause", name=escape_markdown(line["new"]),
                              note=escape_markdown(content().conditions[line["new"]]["at_maximum"])))
        elif key == "durations":
            out.append(render("condition_durations", name=escape_markdown(line["asked"]),
                              until=escape_markdown(line["new"])))
        elif key == "ending":
            out.append(render("condition_lasts", until=escape_markdown(line["new"]),
                              removal=escape_markdown(content().conditions[line["asked"]]["removal"])))
        elif key == "condition":
            out.append(_condition_line(line))
        elif key in (*CRITICAL, *CONDITION):
            value = line["new"]
            if key == "cw_treated":
                value = render("answer_yes" if value else "answer_no")
            out.append(render("sheet_changed", field=render("field_"+key), row=f" #{line['row']}",
                              value=escape_markdown(str(value)) or "—"))
        elif key == "remains" and line is remains[0]:
            out.append(render("critical_remains", conditions=escape_markdown(", ".join(
                condition_label(item["asked"], item["new"]) + (f" [{item['old']}]" if item["old"] else "")
                for item in remains))))
        elif key == "also_from":
            out.append(render("critical_also_from", name=escape_markdown(line["asked"]),
                              wounds=", ".join(f"#{n}" for n in line["new"].split(", "))))
        elif key in FACTS:
            out.append(fact_text(key, line["new"], line["asked"]))
    if kind not in ("damage", "heal") and out:
        out[0] = render("wound_whose", name=name, line=out[0])  # those two already name the character
    return out
