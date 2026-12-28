"""Owner writes. Check the new values together before saving a form."""
from engine.table.changes import InvalidEdit, copy_name, counter_edit, text_edit, valid_name
from engine.table.contracts import revise
from engine.table.journal import Line
from engine.table.outcomes import direct_message, finish_refusal, refuse, sheet_deleted, sheet_done
from engine.table.records import Outcome
from engine.text.i18n import Msg

from eotebot import sheet
from eotebot.content import content


def start_sheet(call, name, variant):
    if not valid_name(name) or variant != "eote":
        return refuse("sheet_bad_name")
    call.tx.execute("INSERT INTO eote_sheets(character_id) VALUES(?)", (call.character,))
    call.journal.event("create", call.character, lines=(Line("name", None, name),))
    return sheet_done(call.character)


def finish_sheet(call):
    tx, character = call.tx, call.character
    row = sheet.sheet(tx, character)
    if refusal := finish_refusal(row["finished"], "sheet_ready"):
        return refusal
    if absent := sheet.missing(row, sheet.scores(tx, character)):
        return refuse("sheet_missing", fields=", ".join(absent))
    if not call.confirmed:
        return Outcome("needs", need=sheet.creation_state(tx, character).need)
    tx.execute("UPDATE eote_sheets SET finished=1 WHERE character_id=?", (character,))
    revise(tx, character)
    call.journal.event("finish", character, lines=(Line("finished", 0, 1),))
    return sheet_done(character)


def copy_sheet(call, source, target):
    tx = call.tx
    name = copy_name(tx, target)
    if name is None:
        return refuse("sheet_bad_name")
    columns = ",".join(sheet.COLUMNS)
    tx.execute(f"INSERT INTO eote_sheets SELECT ?,{columns} FROM eote_sheets WHERE character_id=?", (target, source))
    tx.execute("INSERT INTO eote_scores SELECT ?,code,score FROM eote_scores WHERE character_id=?", (target, source))
    rows = {}
    for key, skill in sheet.skills(tx, source).items():
        rows[skill["skill_id"]] = tx.execute(
            "INSERT INTO eote_skills(character_id,code,rank,career_skill) VALUES(?,?,?,?)",
            (target, key, skill["rank"], skill["career_skill"])).lastrowid
    call.journal.event("copy", source, lines=(Line("copy_name", None, name),))
    return sheet_done(target, rows={"eote_skills": rows})


def forget_sheet(call, character):
    name = sheet.sheet(call.tx, character)["name"]
    call.journal.event("delete", character, lines=(Line("name", name, None),))
    return sheet_deleted(name, "sheet_deleted")


def edit(call, change):
    tx, character = call.tx, call.character
    form = change.data.get("form")
    allowed = sheet.forms().get(form, ())
    row = sheet.sheet(tx, character)
    numbers = sheet.scores(tx, character)
    skill = None
    if not allowed or not change.fields:
        return refuse("sheet_invalid")
    if form == "skill":
        selected = change.fields[0].row
        skill = next((s for s in sheet.skills(tx, character).values() if s["skill_id"] == selected), None)
        if not skill:
            return refuse("sheet_select")
    lines = []
    for field in change.fields:
        key = field.key
        if key not in allowed or field.row != (skill["skill_id"] if skill else None):
            return refuse("sheet_invalid")
        if key in sheet.TEXT:
            try:
                value = text_edit(field, sheet.TEXT[key], verbatim=key == "notes")
            except InvalidEdit:
                return refuse("sheet_invalid")
            if key == "name" and not valid_name(value):
                return refuse("sheet_bad_name")
            if key in ("career", "species") and not value:
                return refuse("sheet_missing", fields=sheet.label(key))
        else:
            limits = sheet.bounds(key)
            try:
                value = counter_edit(field, limits, absolute=True)
            except InvalidEdit:
                return refuse("sheet_bounds", field=sheet.label(key), low=limits.low, high=limits.high)
        dest, column = (numbers, key[6:]) if key.startswith("score:") else (skill or row, key)
        if value != dest.get(column):
            lines.append(Line(key, dest.get(column), value, row=field.row))
            dest[column] = value
    if row["wounds"] > 2 * (row["wound_threshold"] or 0):
        return refuse("sheet_wounds", high=2 * (row["wound_threshold"] or 0))
    if lines:
        if skill:
            tx.execute("UPDATE eote_skills SET rank=?,career_skill=? WHERE character_id=? AND skill_id=?",
                       (skill["rank"], skill["career_skill"], character, skill["skill_id"]))
        elif form in ("first", "second"):
            tx.executemany("INSERT INTO eote_scores VALUES(?,?,?) ON CONFLICT(character_id,code) "
                           "DO UPDATE SET score=excluded.score", [(character, k, v) for k, v in numbers.items()])
        else:
            tx.execute("UPDATE characters SET name=? WHERE character_id=?", (row["name"], character))
            tx.execute("UPDATE eote_sheets SET species=?,career=?,specialisations=?,wound_threshold=?,wounds=?,"
                       "strain_threshold=?,strain=?,soak_extra=?,ranged=?,melee=?,notes=? WHERE character_id=?",
                       (*[row[k] for k in sheet.COLUMNS[1:]], character))
        revise(tx, character)
        call.journal.event("edit", character, lines=tuple(lines))
    return sheet_done(character)


def make_change(call, change):
    tx, character = call.tx, call.character
    if not character or call.authority != "owner" or change.target != character:
        return refuse("sheet_owner")
    if change.kind == "edit":
        return edit(call, change)
    if change.data.get("section") != "skills":
        return refuse("sheet_invalid")
    taken = sheet.skills(tx, character)
    if change.kind == "take" and change.data.get("list") == "skills":
        code = change.data.get("entry")
        if code not in content().skills:
            return refuse("sheet_select")
        if code in taken:
            return refuse("sheet_known")
        number = tx.execute("INSERT INTO eote_skills(character_id,code) VALUES(?,?)", (character, code)).lastrowid
        call.journal.event("take", character, lines=(Line("skill", None, code, row=number),))
    elif change.kind == "remove":
        number = change.data.get("row")
        code = next((k for k, s in taken.items() if s["skill_id"] == number), None)
        if not code:
            return refuse("sheet_select")
        tx.execute("DELETE FROM eote_skills WHERE character_id=? AND skill_id=?", (character, number))
        call.journal.event("remove", character, lines=(Line("skill", code, None, row=number),
                           *(Line(k, taken[code][k], None, row=number) for k in sheet.SKILL)))
    else:
        return refuse("sheet_invalid")
    revise(tx, character)
    return sheet_done(character)


def tell(tx, result, viewer, place):
    if (lines := direct_message(result, place)) is not None:
        return lines
    return (Msg("sheet_saved"),) if place == "private" else ()
