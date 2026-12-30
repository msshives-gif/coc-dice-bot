"""Typed weapon rows and the injury register. Each belongs to the sheet through its stable number."""
import json
import re

from engine.table import contracts as c
from engine.table.changes import InvalidEdit, text_edit
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed
from eotebot.content import content
from eotebot.dice import short_name


FIELDS = dict(weapon_name=45, weapon_skill=32, profile=48, qualities=180, weapon_note=80)
TABLES = {
    "weapons": ("weapon_id", "name skill damage adds rating band qualities note"),
    "injuries": ("injury_id", "total code severity label effect test_id version"),
}


def storage():
    for key, (_, columns) in TABLES.items():
        yield c.Storage("eote_" + key, "character_id", tuple(columns.split()), True, True)


def copy(tx, source, target):
    maps = {"eote_weapons": {}, "eote_injuries": {}}
    for number in rows(tx, source):
        maps["eote_weapons"][number] = tx.execute(
            "INSERT INTO eote_weapons(character_id,name,skill,damage,adds,rating,band,qualities,note) "
            "SELECT ?,name,skill,damage,adds,rating,band,qualities,note FROM eote_weapons WHERE weapon_id=?",
            (target, number)).lastrowid
    for number in rows(tx, source, "injuries"):
        maps["eote_injuries"][number] = tx.execute(
            "INSERT INTO eote_injuries(character_id,total,code,severity,label,effect,test_id,version) "
            "SELECT ?,total,code,severity,label,effect,test_id,version FROM eote_injuries WHERE injury_id=?",
            (target, number)).lastrowid
    return maps


def rows(tx, n, key="weapons"):
    pk, _ = TABLES[key]
    return {r[pk]: dict(r) for r in tx.execute(
        f"SELECT * FROM eote_{key} WHERE character_id=? ORDER BY {pk}", (n,))}


def form():
    return c.Form("weapon", "section", tuple(
        c.FormField(key, render("hint_" + key), required=i < 3, maximum=limit)
        for i, (key, limit) in enumerate(FIELDS.items())))


def inputs(row):
    tags = ", ".join(k + (f" {v}" if v else "") for k, v in json.loads(row["qualities"]).items())
    profile = f"{'+' if row['adds'] else ''}{row['damage']} {row['rating'] or '-'} {row['band']}"
    return dict(weapon_name=row["name"], weapon_skill=row["skill"], profile=profile,
                qualities=tags, weapon_note=row["note"])


def values(tx, n, revision, keys, purpose):
    if purpose == "edit":
        for key in FIELDS:
            if keys is None or key in keys:
                yield c.Value(key, "", "", revision, ops={"set": c.Bounds()})
    for number, row in rows(tx, n).items():
        for key, value in inputs(row).items():
            if keys is None or key in keys:
                ops = {"set": c.Bounds(), "clear": c.Bounds()} if purpose == "edit" else {}
                yield c.Value(key, value, value, revision, row=number, ops=ops)


def word(rows, value):
    for key, row in rows.items():
        short = row.get("short") or short_name(row["label"])
        if value.casefold() in (key, key.replace("_", " "), row["label"].casefold(), short):
            return key


def parse(fields, book):
    skill = word(book.skills, fields.get("weapon_skill", ""))
    match = re.fullmatch(r"(\+?)([0-9]{1,4})\s+(-|[1-9][0-9]?)\s+(.+)", fields.get("profile", ""))
    if not skill or not match or not fields.get("weapon_name"):
        raise InvalidEdit("profile")
    plus, damage, rating, reach = match.groups()
    band = word(book.bands, reach)
    close = book.skills[skill]["kind"] == "close"
    if not band or (close and book.bands[band]["order"]) or (not close and plus):
        raise InvalidEdit("profile")
    qualities = {}
    if raw := fields.get("qualities"):
        for item in raw.split(","):
            tag = re.fullmatch(r"(.+?)(?:\s+([1-9][0-9]?))?", item.strip())
            key = tag and word(book.qualities, tag[1])
            if not key or key in qualities or bool(tag[2]) != book.qualities[key]["ranked"]:
                raise InvalidEdit("qualities")
            qualities[key] = int(tag[2] or 0)
    row = dict(name=fields["weapon_name"], skill=skill, damage=int(damage), adds=int(bool(plus)),
               rating=0 if rating == "-" else int(rating), band=band, qualities=json.dumps(qualities), note=fields.get("weapon_note", ""))
    if len(inputs(row)["qualities"]) > FIELDS["qualities"]:
        raise InvalidEdit("qualities")
    return row


def edit(call, fields):
    book = content().combat
    if not book:
        return refuse("fight_missing")
    tx, n = call.tx, call.character
    number = fields[0].row if fields else None
    old = rows(tx, n).get(number)
    if number is not None and not old:
        return refuse("sheet_select")
    data = inputs(old) if old else {}
    try:
        for field in fields:
            if field.key not in FIELDS or field.row != number:
                return refuse("sheet_invalid")
            data[field.key] = text_edit(field, FIELDS[field.key])
        row = parse(data, book)
    except InvalidEdit:
        return refuse("fight_profile")
    if old:
        sets = ",".join(key + "=?" for key in row)
        tx.execute(f"UPDATE eote_weapons SET {sets} WHERE weapon_id=?", (*row.values(), number))
    else:
        number = tx.execute("INSERT INTO eote_weapons(character_id,name,skill,damage,adds,rating,band,qualities,note) "
                            "VALUES(?,?,?,?,?,?,?,?,?)", (n, *row.values())).lastrowid
    c.revise(tx, n)
    call.journal.event("equip", n, lines=tuple(Line(k, inputs(old)[k] if old else None, v, row=number)
                                                for k, v in inputs(row).items()))
    return sheet_done(n)


def remove(call, change):
    section, n, tx = change.data["section"], call.character, call.tx
    number = change.data.get("row")
    row = rows(tx, n, section).get(number)
    if not row:
        return refuse("sheet_select")
    if section == "weapons":
        tx.execute("DELETE FROM eote_weapons WHERE weapon_id=?", (number,))
        call.journal.event("unequip", n, lines=tuple(Line(k, v, None, row=number) for k, v in inputs(row).items()))
    else:
        tx.execute("DELETE FROM eote_injuries WHERE injury_id=?", (number,))
        call.journal.event("heal", n, lines=(Line("injury", row["label"], None, row=number),))
    c.revise(tx, n)
    if section == "injuries":
        return c.Outcome("done", detail=Msg("fight_healed"))
    return sheet_done(n)


def describe(row):
    book = content().combat
    tags = []
    for key, rank in json.loads(row["qualities"]).items():
        item = book.qualities[key]
        label = item["label"] + (f" {rank}" if rank else "")
        if item["active"]:
            label += render("fight_active", cost=item["cost"])
        tags.append(label)
    return render("fight_weapon", weapon=escape_typed(row["name"]), skill=book.skills[row["skill"]]["label"],
                  damage=("+" if row["adds"] else "") + str(row["damage"]), rating=row["rating"] or "-",
                  band=book.bands[row["band"]]["label"], tags=", ".join(tags) or "—",
                  note=escape_typed(row["note"]))


def sections(tx, n, *, group=False):
    if content().combat:
        yield c.Section("weapons", render("fight_weapons"), tuple(
            c.Row(i, escape_typed(row["name"]), describe(row)) for i, row in rows(tx, n).items()),
            form="weapon", add=render("fight_add"), remove=render("fight_remove"),
            heading=render("fight_weapons"), intro=render("fight_editor"), empty=render("fight_empty"))
    if group:
        return
    saved = rows(tx, n, "injuries")
    if saved or content().combat:
        yield c.Section("injuries", render("fight_injuries"), tuple(
            c.Row(i, row["label"], render("fight_row", **{k: row[k] for k in ("label", "total", "effect")},
                                         level=row["severity"] or "—")) for i, row in saved.items()),
            remove=render("fight_heal"), heading=render("fight_injuries"), empty=render("fight_clear"))
