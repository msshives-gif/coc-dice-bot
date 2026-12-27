"""Owner edits under the journal lock. Sheet consequences use the same value writers."""
from engine.table.contracts import revise
from engine.table.journal import Line
from engine.table.records import Made, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from moshbot import sheet
from moshbot.content import content


def refused(key, **params):
    return Outcome("refused", Msg(key, **params))


def valid_name(name):
    return isinstance(name, str) and name.strip() and name.isprintable() and len(name) <= 70


def done(character):
    return Outcome("done", redraw=(f"sheet:{character}",))


def start_sheet(call, name, variant):
    if not valid_name(name) or variant != "mosh":
        return refused("sheet_bad_name")
    floor = content().rules["minimum"]
    call.tx.execute("INSERT INTO mosh_sheets(character_id,stress,minimum) VALUES(?,?,?)",
                    (call.character, floor, floor))
    call.journal.event("create", call.character, lines=(Line("name", None, name), Line("stress", None, floor),
                                                      Line("minimum", None, floor)))
    return done(call.character)


def finish_sheet(call):
    row = sheet.sheet(call.tx, call.character)
    if row["finished"]:
        return refused("sheet_ready")
    absent = sheet.missing(row, sheet.scores(call.tx, call.character))
    if absent:
        return refused("sheet_missing", fields=", ".join(absent))
    call.tx.execute("UPDATE mosh_sheets SET finished=1 WHERE character_id=?", (call.character,))
    revise(call.tx, call.character)
    call.journal.event("finish", call.character, lines=(Line("finished", 0, 1),))
    return done(call.character)


def copy_sheet(call, source, target):
    tx = call.tx
    name, = tx.execute("SELECT name FROM characters WHERE character_id=?", (target,)).fetchone()
    if not valid_name(name):
        return refused("sheet_bad_name")
    tx.execute("INSERT INTO mosh_sheets SELECT ?,finished,career,health,max_health,wounds,max_wounds,"
               "stress,minimum,notes FROM mosh_sheets WHERE character_id=?", (target, source))
    tx.execute("INSERT INTO mosh_scores SELECT ?,code,score FROM mosh_scores WHERE character_id=?", (target, source))
    rows = {"mosh_skills": {}, "mosh_conditions": {}}
    for n, code in sheet.learned(tx, source).items():
        rows["mosh_skills"][n] = tx.execute("INSERT INTO mosh_skills(character_id,code) VALUES(?,?)",
                                           (target, code)).lastrowid
    for n, code, note in tx.execute("SELECT condition_id,code,note FROM mosh_conditions "
                                    "WHERE character_id=? ORDER BY condition_id", (source,)).fetchall():
        rows["mosh_conditions"][n] = add_condition(tx, target, note, code)
    call.journal.event("copy", source, lines=(Line("copy_name", None, name),))
    return Outcome("done", made=Made(rows=rows), redraw=(f"sheet:{target}",))


def forget_sheet(call, character):
    name = sheet.sheet(call.tx, character)["name"]
    call.journal.event("delete", character, lines=(Line("name", name, None),))
    return Outcome("done", redraw=("list",), detail=Msg("sheet_deleted", name=escape_markdown(name)))


def add_condition(tx, character, note, code=None):
    return tx.execute("INSERT INTO mosh_conditions(character_id,code,note) VALUES(?,?,?)",
                      (character, code, note)).lastrowid


def save(tx, character, row, numbers):
    tx.execute("UPDATE characters SET name=? WHERE character_id=?", (row["name"], character))
    tx.execute("UPDATE mosh_sheets SET career=?,health=?,max_health=?,wounds=?,max_wounds=?,stress=?,"
               "minimum=?,notes=? WHERE character_id=?", (*[row[k] for k in sheet.COLUMNS[1:]], character))
    tx.executemany("INSERT INTO mosh_scores VALUES(?,?,?) ON CONFLICT(character_id,code) "
                   "DO UPDATE SET score=excluded.score", [(character, k, v) for k, v in numbers.items()])
    revise(tx, character)


def edit(call, change):
    tx, character = call.tx, call.character
    row, numbers = sheet.sheet(tx, character), sheet.scores(tx, character)
    allowed = sheet.forms().get(change.data.get("form"), ())
    if change.data.get("form") == "reminder":
        if len(change.fields) != 1:
            return refused("sheet_invalid")
        field, = change.fields
        note = field.value
        if (field.key != "reminder" or field.row is not None or field.op != "set"
                or not isinstance(note, str) or not note.isprintable() or not 0 < len(note.strip()) <= 140):
            return refused("hint_reminder")
        n = add_condition(tx, character, note.strip(), "private")
        revise(tx, character)
        call.journal.event("reminder", character, lines=(Line("condition", None, note.strip(), row=n),))
        return done(character)
    lines = []
    for field in change.fields:
        key, value = field.key, field.value
        if key not in allowed or field.row is not None or field.op not in ("clear", "set"):
            return refused("sheet_invalid")
        if key == "name":
            if not valid_name(value):
                return refused("sheet_bad_name")
        elif key == "notes":
            if not isinstance(value, str) or len(value) > 400:
                return refused("sheet_invalid")
        elif key == "career":
            value = next((k for k in content().classes if k.casefold() == str(value).strip().casefold()), None)
            if not value:
                return refused("sheet_classes", choices=", ".join(content().classes))
        else:
            try:
                value = int(value)
            except (TypeError, ValueError):
                return refused("sheet_invalid")
            if key == "max_wounds" and value < 0:
                return refused("sheet_bounds")
            if abs(value) > sheet.SCORE_LIMIT:
                return refused("sheet_invalid")
        dest, name = (numbers, key[6:]) if key.startswith("score:") else (row, key)
        if value != dest.get(name):
            lines.append(Line(key, dest.get(name), value))
            dest[name] = value
    if not 0 <= row["minimum"] <= row["stress"] <= content().rules["cap"]:
        return refused("sheet_floor", cap=content().rules["cap"])
    if (row["health"] or 0) < 0 or (row["wounds"] or 0) < 0 or (
            row["max_health"] is not None and row["max_health"] < max(1, row["health"] or 0)):
        return refused("sheet_bounds")
    if lines:
        save(tx, character, row, numbers)
        call.journal.event("edit", character, lines=tuple(lines))
    return done(character)


def make_change(call, change):
    tx, character = call.tx, call.character
    if not character or call.authority != "owner":
        return Outcome("refused", "not_yours")
    if change.kind == "edit":
        return edit(call, change)
    section, n = change.data.get("section"), change.data.get("row")
    if change.kind == "take" and section == change.data.get("list") == "skills":
        code = change.data.get("entry")
        if code not in content().skills or code in sheet.learned(tx, character).values():
            return refused("sheet_known")
        n = tx.execute("INSERT INTO mosh_skills(character_id,code) VALUES(?,?)", (character, code)).lastrowid
        call.journal.event("learn", character, lines=(Line("skill", None, code, row=n),))
    elif change.kind == "suspend" and section == "skills" and n in sheet.learned(tx, character):
        code = sheet.learned(tx, character)[n]
        effects = list(sheet.active(tx, character))
        pending = next(((i, text) for (i, text), (k, _) in zip(sheet.conditions(tx, character), effects)
                        if k == "mute"), None)
        if not pending:
            return Outcome("refused", "out_of_date")
        i, old = pending
        note = render("sheet_suspended", name=old.partition(" · ")[0], skill=content().skills[code]["name"])
        tx.execute("UPDATE mosh_conditions SET code=?, note=? WHERE character_id=? AND condition_id=?",
                   ("mute:" + code, note, character, i))
        call.journal.event("suspend", character, lines=(Line("condition", old, note, row=i),))
    elif change.kind == "remove" and section == "skills" and n in sheet.learned(tx, character):
        code = sheet.learned(tx, character)[n]
        tx.execute("DELETE FROM mosh_skills WHERE character_id=? AND skill_id=?", (character, n))
        call.journal.event("forget", character, lines=(Line("skill", code, None, row=n),))
    elif change.kind == "remove" and section == "conditions" and n in dict(sheet.conditions(tx, character)):
        note = dict(sheet.conditions(tx, character))[n]
        tx.execute("DELETE FROM mosh_conditions WHERE character_id=? AND condition_id=?", (character, n))
        call.journal.event("clear", character, lines=(Line("condition", note, None, row=n),))
    else:
        return Outcome("refused", "out_of_date")
    revise(tx, character)
    return done(character)


def tell(tx, result, viewer, place):
    if isinstance(result, Outcome):
        if isinstance(result.why, Msg):
            return (result.why,)
        if place == "private" and isinstance(result.detail, Msg):
            return (result.detail,)
    return (Msg("sheet_saved"),) if place == "private" else ()
