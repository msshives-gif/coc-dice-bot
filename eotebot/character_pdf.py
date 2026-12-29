"""Translate the installed form into a new typed draft, or project an existing sheet privately."""
from dataclasses import replace
import re

from engine.forms import Omission
from engine.table import results
from engine.table.changes import InvalidEdit, counter_edit, text_edit
from engine.table.contracts import Edit
from engine.table.journal import Line
from engine.table.outcomes import sheet_done
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_lines
from eotebot import changes, sheet
from eotebot.content import content
from eotebot.form_map import OMITTED
from eotebot.sheet_forms import FORMS


def report(notes):
    return "\n".join(render("pdf_note", field=escape_lines(n.field), reason=render(n.reason),
                            value=escape_lines(n.value)) for n in notes)


def _value(value):
    return render("pdf_checked") if value is True else value


def _visible_strain(tx, n, viewer):
    # Concealed checks currently leave the track alone. Guard the provenance as well.
    tests = tx.execute("""
        SELECT DISTINCT json_extract(d.value,'$.id')
        FROM events e, json_each(e.reads) d
        WHERE e.character_id=? AND e.kind='fear_strain' AND json_extract(d.value,'$.kind')='test'
    """, (n,))
    return all(results.readable(tx, test, viewer.user, "private") for test, in tests)


def values(tx, n, viewer):
    table = FORMS.mapping("character")
    row = sheet.sheet(tx, n)
    record = {v.key: v.now for v in sheet.visible(tx, n, viewer, "private", row)}
    notes = []
    record.pop("notes", None)
    if not _visible_strain(tx, n, viewer):
        record.pop("strain")
        notes.append(Omission(sheet.label("strain"), "", "pdf_hidden"))
    extra = record.pop("soak_extra")
    base = record.get("score:" + content().soak)
    record["soak"] = base + extra if base is not None else f"+{extra}"
    for order, (code, skill) in enumerate(sheet.skills(tx, n).items(), 1):
        flag = "Y" if skill["career_skill"] else "N"
        record["career_skill:" + code] = f"{flag} {order}"
        for rank in range(1, skill["rank"] + 1):
            record[f"rank:{code}:{rank}"] = True
    fields = {field: False if kind == "check" else "" for field, kind in table.kinds.items() if kind not in OMITTED}
    for key, value in record.items():
        if value is None:
            continue
        if isinstance(value, str) and ("\r" in value or "\x00" in value):
            notes.append(Omission(sheet.label(key), value, "pdf_control"))
            continue
        fields[table.names[key]] = value if type(value) is bool else str(value)
    notes.append(Omission(render("pdf_history"), "", "pdf_local"))
    return record["name"], fields, notes


def _skill_rows(data, reject):
    rows = []
    for code in content().skills:
        key = "career_skill:" + code
        mark = data[key].strip().casefold()
        ticks = [f"rank:{code}:{i}" for i in range(1, 6) if data[f"rank:{code}:{i}"]]
        if not mark and not ticks:
            continue
        match = re.fullmatch(r"(y|yes|x|1|n|no|0)(?: +([1-9][0-9]?))?", mark)
        if (mark and not match) or any(k != f"rank:{code}:{i}" for i, k in enumerate(ticks, 1)):
            for box in ([key] if mark else []) + ticks:
                reject(box, "pdf_skill")
            continue
        flag = int(bool(match and match[1] in ("y", "yes", "x", "1")))
        order = int(match[2]) if match and match[2] else 100
        rows.append((order, code, len(ticks), flag))
    return sorted(rows, key=lambda row: row[0])


def _soak(raw, base):
    value = raw.strip()
    if value.startswith("+") and base is None:
        return int(value) if value[1:].isdecimal() and int(value) <= sheet.LIMIT else None
    if not value.isdecimal() or base is None:
        return None
    extra = int(value) - base
    return extra if 0 <= extra <= sheet.LIMIT else None


def _extras(raw, table, row, notes):
    bound = set(table.names.values())
    for field, kind in table.kinds.items():
        if field in bound or not (value := raw.get(field)):
            continue
        why = "pdf_excluded" if kind in OMITTED else "pdf_no_room"
        if kind == "text":
            text = "\n".join(filter(None, (row["notes"], field, value)))
            if len(text) <= sheet.TEXT["notes"]:
                row["notes"] = text
                why = "pdf_in_notes"
        notes.append(Omission(field, "" if kind in OMITTED else _value(value), why))


def draft(call, raw):
    tx, n = call.tx, call.character
    table = FORMS.mapping("character")
    data = {k: raw[v] for k, v in table.names.items()}
    notes = []

    def reject(key, why="pdf_invalid"):
        notes.append(Omission(FORMS.box("character", table.names[key]), _value(data[key]), why))

    row = sheet.sheet(tx, n)
    numbers = {}
    for key, value in data.items():
        if key in ("name", "soak") or key.startswith(("career_skill:", "rank:")) or value == "":
            continue
        edit = Edit(key, "set", value)
        try:
            if key in sheet.TEXT:
                row[key] = text_edit(edit, sheet.TEXT[key])
                if not row[key]:
                    reject(key)
            else:
                if not re.fullmatch(r"[+-]?\d+", value.strip()):
                    raise InvalidEdit(key)
                number = counter_edit(edit, sheet.bounds(key), absolute=True)
                if key.startswith("score:"):
                    numbers[key[6:]] = number
                else:
                    row[key] = number
        except InvalidEdit:
            reject(key)
    if row["wounds"] > changes.wound_limit(row):
        reject("wounds", "pdf_wounds")
        row["wounds"] = 0
    if data["soak"]:
        extra = _soak(data["soak"], numbers.get(content().soak))
        if extra is None:
            reject("soak", "pdf_soak")
        else:
            row["soak_extra"] = extra
    _extras(raw, table, row, notes)
    changes.save_details(tx, n, row)
    changes.save_scores(tx, n, numbers)
    lines = [Line(k, None, row[k]) for k in ("name", *sheet.COLUMNS[1:]) if row[k] not in (None, "")]
    lines.extend(Line("score:" + k, None, value) for k, value in numbers.items())
    for _, code, rank, flag in _skill_rows(data, reject):
        ident = tx.execute("INSERT INTO eote_skills(character_id,code,rank,career_skill) VALUES(?,?,?,?)",
                           (n, code, rank, flag)).lastrowid
        lines.extend((Line("skill", None, code, row=ident), Line("rank", None, rank, row=ident),
                      Line("career_skill", None, flag, row=ident)))
    call.journal.event("create", n, lines=tuple(lines))
    detail = Msg("pdf_created", sheet=n, notes=report(notes))
    return replace(sheet_done(n), redraw=(f"edit:{n}",), detail=detail)
