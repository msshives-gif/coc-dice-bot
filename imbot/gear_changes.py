"""Weapons, armour and gear on the sheet: taken from the lists, typed, reloaded, switched, worn, removed.

Only the caller owns the transaction. Every write saves one "gear" event and raises the sheet revision.
The bot keeps the encumbrance conditions in step with the load (p. 122) and names what it did.
"""
from __future__ import annotations

from dataclasses import replace

from engine.storage.one_tx import one_tx
from engine.table.contracts import Change, Edit
from engine.table.journal import Line
from engine.table.outcomes import refuse as _refuse
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot import gear, gear_sheet as gs
from imbot.content import content
from imbot.gear_forms import PARSE, UNKNOWN, FormError, _typed, _whole
from imbot.payments import revise
from imbot.sheet import derived, suit_change, suit_text
from imbot.wound_changes import unsaved
from imbot.wound_text import condition_line, sheet_name


def _done(call, row=None):
    return Outcome("done", redraw=(f"sheet:{call.character}",) + ((f"row:{row}",) if row else ()))


def _find(call, section, data):
    table, key = gs.TABLES[section]
    row = data.get("row")
    if type(row) is not int or not 0 < row < 2**63:
        return None
    return call.tx.execute(f"SELECT * FROM {table} WHERE {key}=? AND character_id=?", (row, call.character)).fetchone()


def _count(call, section):
    table, _ = gs.TABLES[section]
    return call.tx.execute(f"SELECT count(*) FROM {table} WHERE character_id=?", (call.character,)).fetchone()[0]


def settle(call):
    """Keep the encumbrance conditions in step with the load (p. 122, W43) by `im_conditions.load`, never the source:
    1 the load's alone, 2 beside another cause (any other writer makes a 1 a 2). Over a threshold a missing condition
    comes at step 1 (1), one there is held too (2; a step more is the GM's, p. 356); under it a 1 goes, a 2 stays."""
    tx, character = call.tx, call.character
    weight = gs.load(tx, character)
    blank = gs.missing_limit(tx, character) if weight.limit is None else None  # kept, to read the same later
    lines = [Line("load", blank, weight.total, weight.limit)]
    for step, key in enumerate(("over", "double"), 1):
        name = content().armoury["encumbrance"][key]
        found = tx.execute("SELECT condition_id, grade, source, load FROM im_conditions WHERE character_id=? AND name=?",
                           (character, name)).fetchone()
        if weight.limit is None:
            if found and found["load"]:
                lines.append(Line("load_unknown", None, name, gs.missing_limit(tx, character), found["condition_id"]))
            continue
        if weight.state >= step and not found:
            row = tx.execute("INSERT INTO im_conditions(character_id,name,grade,load) VALUES (?,?,1,1)",
                             (character, name)).lastrowid
            lines.append(Line("condition", None, 1, name, row))
        elif weight.state >= step and not found["load"]:
            tx.execute("UPDATE im_conditions SET load=2 WHERE condition_id=?", (found["condition_id"],))
            lines.append(Line("load_held", None, name, found["grade"], found["condition_id"]))
        elif weight.state < step and found and found["load"]:
            if found["load"] == 1:  # the load's alone: nothing else gained, raised or wrote on it since
                tx.execute("DELETE FROM im_conditions WHERE condition_id=?", (found["condition_id"],))
                lines.append(Line("condition", 1, None, name, found["condition_id"]))
            else:
                tx.execute("UPDATE im_conditions SET load=0 WHERE condition_id=?", (found["condition_id"],))
                lines.append(Line("load_released", None, name, found["grade"], found["condition_id"]))
    return lines


def _maximum(call, section):
    return derived(call.tx, call.character)["maximum"] if section == "armour" else None


def _record(call, lines, row=None, *, load=True, before=None):
    if before is not None:
        item = next(line for line in lines if line.key in ("added", "removed", "about", "power", "worn"))
        cause, name = item.key, item.new
        if cause == "power":
            cause, name = ("on" if item.new else "off"), item.asked
        elif cause == "worn":
            cause, name = ("worn" if item.new else "carried"), item.asked
        elif cause == "removed":
            name = item.old
        elif cause == "about":
            cause = "changed"
        lines += suit_change(call.tx, call.character, before, name, cause)
    if load:
        lines = [*lines, *settle(call)]
    call.journal.event("gear", call.character, lines=tuple(lines))
    revise(call.tx, call.character)
    return _done(call, row)


# --- taking from the list -----------------------------------------------------------------------------------------

def take(call, data):
    section, entry = data.get("section"), data.get("entry")
    if section not in gs.TABLES or data.get("list") != section or not isinstance(entry, str):
        return Outcome("refused", "unavailable")
    if _count(call, section) >= gs.ROW_LIMIT:
        return _refuse("gear_full", limit=gs.ROW_LIMIT)
    before = _maximum(call, section)
    added = insert_item(call, section, entry)
    if isinstance(added, Outcome):
        return added
    return _record(call, [added], added.row, before=before)


def insert_item(call, section, entry):
    """One catalogue row for ordinary entry or a guided grant. Caller records and settles the load."""
    armoury, tx, character = gs.armoury(), call.tx, call.character
    if section == "weapons" and entry in armoury["weapons"]:
        found = armoury["weapons"][entry]
        # p. 132: a ranged weapon comes with two magazines, one of them loaded. One that recharges has no spare.
        spares = gs.starting_spares(found)
        # A quality the item always has is on the row; the weight the table prints already counts it (W30).
        weight = found["encumbrance"] - sum(armoury["qualities"][q]["encumbrance"] for q in found["qualities"])
        row = tx.execute("INSERT INTO im_weapons(character_id,entry,name,type,skill,specialisation,damage,bonus,range,"
                         "magazine,loaded,spares,traits,qualities,ammunition,encumbrance) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (character, entry, found["name"], found["type"], found["skill"], found["specialisation"],
                          found["damage"], ",".join(found["bonus"]), found["range"], found["magazine"],
                          found["magazine"], spares, ", ".join(found["traits"]), ", ".join(found["qualities"]),
                          found["ammunition"], max(0, weight))).lastrowid
        name = found["name"]
        weapon = next(w for w in gs.weapons(tx, character) if w["weapon_id"] == row)
        size = gear.profile(weapon, {}, armoury).magazine  # loaded as it is used, with what it comes loaded with
        tx.execute("UPDATE im_weapons SET loaded=? WHERE weapon_id=?", (size, row))
    elif section == "armour" and entry in armoury["armour"]:
        found = armoury["armour"][entry]
        carried = found["worn"] if found["carried"] is None else found["carried"]
        row = tx.execute("INSERT INTO im_armour(character_id,entry,name,type,areas,armour,worn_encumbrance,"
                         "carried_encumbrance,traits) VALUES (?,?,?,?,?,?,?,?,?)",
                         (character, entry, found["name"], found["type"], ", ".join(found["areas"]), found["armour"],
                          found["worn"], carried, ", ".join(found["traits"]))).lastrowid
        name = found["name"]
    elif section == "armour" and entry in armoury["force_fields"]:
        found = armoury["force_fields"][entry]
        # p. 142: only one field is active at a time, so a second one arrives switched off.
        active = not tx.execute("SELECT 1 FROM im_armour WHERE character_id=? AND protection<>'' AND powered=1",
                                (character,)).fetchone()
        row = tx.execute("INSERT INTO im_armour(character_id,entry,name,protection,overload,worn_encumbrance,"
                         "carried_encumbrance,powered) VALUES (?,?,?,?,?,?,?,?)",
                         (character, entry, found["name"], found["protection"], found["overload"],
                          found["encumbrance"], found["encumbrance"], int(active))).lastrowid
        name = found["name"]
    elif section == "gear" and entry in armoury["gear"]:
        found = armoury["gear"][entry]
        row = tx.execute("INSERT INTO im_gear(character_id,entry,name,encumbrance,adds,worn) VALUES (?,?,?,?,?,?)",
                         (character, entry, found["name"], found["encumbrance"], found["limit"],
                          int(bool(found["limit"])))).lastrowid
        name = found["name"]
    else:
        return _refuse("gear_gone")
    return Line("added", None, name, section, row)


# --- buttons on a row ---------------------------------------------------------------------------------------------

def reload(call, data):
    found = _find(call, "weapons", data)
    if not found:
        return _refuse("gear_missing")
    row = gs.weapons(call.tx, call.character)
    weapon = next(w for w in row if w["weapon_id"] == found["weapon_id"])
    size = gear.profile(weapon, gs.scores(call.tx, call.character), gs.armoury()).magazine
    entry = gs.armoury()["weapons"].get(weapon["entry"])
    recharge = bool(entry) and entry["reload"] == "recharge"
    needs = 0 if recharge else gear.spares_needed(weapon, gs.armoury())
    why = gear.reload(size, weapon["loaded"], weapon["spares"], needs=needs, quantity=weapon["quantity"])
    if why:
        return _refuse("gear_reload_" + why, name=escape_markdown(weapon["name"]), needs=needs, spares=weapon["spares"])
    call.tx.execute("UPDATE im_weapons SET loaded=?, spares=spares-? WHERE weapon_id=?",
                    (size, needs, weapon["weapon_id"]))
    # A recharging item is marked recharged by hand once its time has passed (PG 85): it uses no spare.
    lines = [Line("recharged" if recharge else "reloaded", weapon["loaded"], size, weapon["spares"] - needs,
                  weapon["weapon_id"]),
             Line("about", None, weapon["name"], "weapons", weapon["weapon_id"])]
    return _record(call, lines, weapon["weapon_id"], load=False)


def power(call, data):
    section = data.get("section")
    if section not in ("weapons", "armour"):
        return Outcome("refused", "unavailable")
    found = _find(call, section, data)
    if not found:
        return _refuse("gear_missing")
    table, key = gs.TABLES[section]
    kinds = gs.armoury()["weapon_types" if section == "weapons" else "armour_types"]
    kind = kinds.get(found["type"])
    field = section == "armour" and found["protection"]
    if not field and not (kind and kind["powered"]):
        return _refuse("gear_no_power", name=escape_markdown(found["name"]))
    before = _maximum(call, section)
    now = 1 - found["powered"]
    repaired = bool(field and now and found["collapsed"])
    if repaired and not call.confirmed:  # p. 142: a collapsed field works again only once repaired
        return Outcome("needs", need=Need(("repaired",), render("gear_field_repair_ask",
                                                                name=escape_markdown(found["name"])), {"row": found[key]}))
    lines = fields_off(call, found[key]) if field and now else []
    call.tx.execute(f"UPDATE {table} SET powered=? WHERE {key}=?", (now, found[key]))
    if repaired:
        call.tx.execute("UPDATE im_armour SET collapsed=0 WHERE armour_id=?", (found[key],))
    lines.insert(0, Line("power", found["powered"], now, found["name"], found[key]))
    if repaired:
        lines.insert(1, Line("repaired", 1, 0, found["name"], found[key]))
    return _record(call, lines, found[key], load=section == "armour", before=before)


def fields_off(call, keep):
    """p. 142: one field active at a time. Switch the others off first (storage holds the same rule)."""
    lines = []
    for other, name in call.tx.execute("SELECT armour_id, name FROM im_armour WHERE character_id=? AND "
                                       "protection<>'' AND powered=1 AND armour_id<>?", (call.character, keep)).fetchall():
        call.tx.execute("UPDATE im_armour SET powered=0 WHERE armour_id=?", (other,))
        lines.append(Line("power", 1, 0, name, other))
    return lines


def wear(call, data):
    section = data.get("section")
    if section not in ("armour", "gear"):
        return Outcome("refused", "unavailable")
    found = _find(call, section, data)
    if not found or (section == "armour" and found["protection"]):
        return _refuse("gear_missing")
    table, key = gs.TABLES[section]
    before = _maximum(call, section)
    now = 1 - found["worn"]
    call.tx.execute(f"UPDATE {table} SET worn=? WHERE {key}=?", (now, found[key]))
    return _record(call, [Line("worn", found["worn"], now, found["name"], found[key])], found[key], before=before)


def outer(call, data):
    found = _find(call, "armour", data) if data.get("section") == "armour" else None
    if not found:
        return _refuse("gear_missing")
    if found["armour"] is None:  # a shield or a field: never the outermost armour (W16)
        return _refuse("gear_not_stacking", name=escape_markdown(found["name"]))
    now = 1 - found["outer"]
    call.tx.execute("UPDATE im_armour SET outer=? WHERE armour_id=?", (now, found["armour_id"]))
    return _record(call, [Line("outer", found["outer"], now, found["name"], found["armour_id"])], found["armour_id"],
                   load=False)


def roll(call, data):
    """Roll the item table a listed weapon names (PG 80). What it changes is typed by the table."""
    found = _find(call, "weapons", data) if data.get("section") == "weapons" else None
    entry = gs.armoury()["weapons"].get(found["entry"]) if found else None
    table = gs.armoury()["item_tables"].get(entry["table"]) if entry else None
    if not table:
        return _refuse("gear_missing")
    if found["rolled"]:
        return _refuse("gear_rolled_once", name=escape_markdown(found["name"]), result=escape_markdown(found["rolled"]))
    face, = call.dice(1, table["die"])
    result = next(r for r in table["rows"] if r["min"] <= face <= r["max"])
    if table["once"]:  # always posted; kept on the row, its effect typed by hand, when rolled once (PG 80, 89)
        call.tx.execute("UPDATE im_weapons SET rolled=? WHERE weapon_id=?",
                        (f"{table['name']} {face}: {result['name']}", found["weapon_id"]))
    lines = [Line("rolled", None, face, table["name"], found["weapon_id"]),
             Line("about", None, found["name"], "weapons", found["weapon_id"])]
    return _record(call, lines, found["weapon_id"], load=False)


def unroll(call, data):
    """The GM allows the table to be rolled again: the kept result is cleared, publicly."""
    found = _find(call, "weapons", data) if data.get("section") == "weapons" else None
    if not found or not found["rolled"]:
        return _refuse("gear_missing")
    call.tx.execute("UPDATE im_weapons SET rolled='' WHERE weapon_id=?", (found["weapon_id"],))
    lines = [Line("unrolled", found["rolled"], None, None, found["weapon_id"]),
             Line("about", None, found["name"], "weapons", found["weapon_id"])]
    return _record(call, lines, found["weapon_id"], load=False)


def remove(call, data):
    section = data.get("section")
    found = _find(call, section, data)
    if not found:
        return _refuse("gear_missing")
    table, key = gs.TABLES[section]
    if not call.confirmed:
        return Outcome("needs", need=Need(("remove",), render("gear_remove_ask", id=found[key],
                                                              name=escape_markdown(found["name"])), {"row": found[key]}))
    before = _maximum(call, section)
    call.tx.execute(f"DELETE FROM {table} WHERE {key}=?", (found[key],))
    return _record(call, [Line("removed", found["name"], None, section, found[key])], before=before)


# --- typed forms --------------------------------------------------------------------------------------------------

CREATES = {"weapon": "weapons", "armour": "armour", "item": "gear"}
SECTION = {"weapon": "weapons", "weapon_more": "weapons", "weapon_load": "weapons", "armour": "armour",
           "armour_more": "armour", "item": "gear"}
NEW_WEAPON = {"traits": "", "qualities": "", "modifications": "", "bonus": "", "type": "", "entry": "", "powered": 1,
              "damage": None, "range": "", "magazine": None, "loaded": None, "encumbrance": 0, "ammunition": "",
              "quantity": 1, "spares": 0, "skill": "", "specialisation": "", "rolled": ""}
NEW_ARMOUR = {"areas": "", "armour": None, "protection": "", "overload": None, "powered": 1, "traits": "", "qualities": ""}


def import_row(call, form, values):
    """Take the named item with any printed corrections, or roll back the whole row."""
    section = CREATES[form]
    matches = gs.import_matches(section, values[gs.FORMS[form][0]])
    if len(matches) > 1 or _count(call, section) >= gs.ROW_LIMIT:
        return False
    with one_tx(call.tx) as tx:
        added = None
        if matches:
            added = insert_item(call, section, matches[0][0])
            current = gs.form_values(tx, call.character)
            values = {k: v for k, v in values.items() if v and current[k, added.row] != v}
            if not values:
                _record(call, [added], added.row)
                return True
        edits = tuple(Edit(k, "set", v, added.row if added else None) for k, v in values.items() if v)
        change = Change("edit", call.character, edits, "")
        if section_form(call, change, form, together=True, added=added).status != "done":
            tx.discard()
            return False
    return True


def section_form(call, change, form, *, together=False, added=None):
    """Every field is checked against the row as it would be after the save; nothing is saved in part."""
    fields = {e.key: e for e in change.fields}
    allowed = set(gs.FORMS[form])
    if together and form == "weapon":
        # A single printed row spans three editor tabs. Validate it as one final profile.
        allowed.update(gs.WEAPON_MORE, gs.WEAPON_LOAD)
    if (len(fields) != len(change.fields) or not fields.keys() <= allowed
            or len({e.row for e in change.fields}) != 1):
        return Outcome("refused", Msg("sheet_invalid"))
    section, row = SECTION[form], change.fields[0].row
    before = _maximum(call, section)
    table, key = gs.TABLES[section]
    old = None
    if row is not None:
        old = call.tx.execute(f"SELECT * FROM {table} WHERE {key}=? AND character_id=?", (row, call.character)).fetchone()
        if not old:
            return unsaved("gear_missing")
    elif form not in CREATES:
        return unsaved("gear_missing")
    elif _count(call, section) >= gs.ROW_LIMIT:
        return unsaved("gear_full", limit=gs.ROW_LIMIT)
    notes = []
    try:
        values = {}
        for name, edit in fields.items():
            columns, parse = PARSE[name]
            parsed = parse(_typed(edit), name)
            values.update(zip(columns, parsed) if isinstance(columns, tuple) else ((columns, parsed),))
        if old is None and not values.get("name"):
            raise FormError("gear_name")
        if section == "weapons":
            notes = _check_weapon(call, old, values)
        elif section == "armour":
            notes = _check_armour(call, old, values, row)
    except FormError as exc:
        return _refuse(exc.code, **exc.params)
    if old is None:
        names = ",".join(values)
        row = call.tx.execute(f"INSERT INTO {table}(character_id,{names}) VALUES (?{',?' * len(values)})",
                              (call.character, *values.values())).lastrowid
        lines = [Line("added", None, values["name"], section, row), Line("typed", None, 1, row=row)]
        return _record(call, lines + [replace(line, row=row) for line in notes], row, before=before)
    changed = {column: value for column, value in values.items() if old[column] != value}
    if not changed:
        return _record(call, [added], row) if added else _done(call, row)
    call.tx.execute(f"UPDATE {table} SET {', '.join(c + '=?' for c in changed)} WHERE {key}=?", (*changed.values(), row))
    shown = gs.form_values(call.tx, call.character)
    lines = [Line(name, None, shown.get((name, row), ""), None, row) for name in fields
             if any(column in changed for column in (PARSE[name][0] if isinstance(PARSE[name][0], tuple)
                                                     else (PARSE[name][0],)))]
    lines.append(Line("about", None, old["name"] if "name" not in changed else changed["name"], section, row))
    if added:
        lines.insert(0, added)
    return _record(call, lines + notes, row, before=before)


def _merged(old, values, blank):
    return {**blank, **(dict(old) if old is not None else {}), **values}


def _check_weapon(call, old, values):
    """The weapon as it would be: fittings it can take, a load it can hold (pp. 132, 137; W31)."""
    data = gs.armoury()
    row = _merged(old, values, NEW_WEAPON)
    weapon = {**row, **{k: gear.names(row[k]) for k in ("traits", "qualities", "modifications", "bonus")}}
    arrives = values.get("magazine") is not None and (old is None or old["magazine"] is None) and "loaded" not in values
    base = gear.profile({**weapon, "modifications": [], "ammunition": ""}, {}, data).traits
    for key in weapon["modifications"]:
        mod = data["modifications"][key]
        problem = gear.fitting_problem(weapon, base, mod, data)
        if problem and (problem == "type" or not mod["discretion"]):
            raise FormError("gear_fits", name=escape_markdown(mod["name"]), fits=escape_markdown(mod["fits"].rstrip(".")))
    load = row["ammunition"]
    if load.startswith(UNKNOWN) or (load in data["weapons"] and not gear.launches(
            data["weapons"].get(row["entry"]), data["weapons"][load], data)):
        name = data["weapons"][load]["name"] if load in data["weapons"] else load.removeprefix(UNKNOWN)
        raise FormError("gear_ammunition", name=escape_markdown(name),
                        listed=escape_markdown(", ".join(gs.ammunition_for(weapon)) or "—"))
    size = gear.profile(weapon, gs.scores(call.tx, call.character), data).magazine
    if arrives:
        values["loaded"] = size  # a new magazine arrives full, of what its load allows (p. 133: half)
    if arrives or row["loaded"] is None or (size is not None and row["loaded"] <= size):
        return []
    if "loaded" in values:
        raise FormError("gear_loaded", size=size) if size is not None else FormError("gear_no_magazine")
    values["loaded"] = size  # a smaller magazine holds what fits, and the answer says so; a cleared one, nothing
    return [Line("clamped", row["loaded"], size, None, old["weapon_id"])] if size is not None else []


def _check_armour(call, old, values, row_id):
    """A force field is a row of its own; a new one waits switched off while another is on (p. 142)."""
    row = _merged(old, values, NEW_ARMOUR)
    if not row["protection"]:
        return []
    if gear.names(row["areas"]) or row["armour"] is not None:
        raise FormError("gear_field_alone")
    was_field = old is not None and old["protection"]
    other = call.tx.execute("SELECT name FROM im_armour WHERE character_id=? AND protection<>'' AND powered=1 "
                            "AND armour_id IS NOT ?", (call.character, row_id)).fetchone()
    if not was_field and row["powered"] and other:
        values["powered"] = 0
        return [Line("field_waits", None, row["name"], other["name"], row_id)]
    return []


def money(call, change):
    fields = {e.key: e for e in change.fields}
    if len(fields) != len(change.fields) or not fields.keys() <= set(gs.MONEY) or any(e.row is not None for e in fields.values()):
        return Outcome("refused", Msg("sheet_invalid"))
    old = call.tx.execute("SELECT solars, sundries FROM im_sheets WHERE character_id=?", (call.character,)).fetchone()
    try:
        new = {key: 0 if edit.op == "clear" else _whole(_typed(edit), key) for key, edit in fields.items()}
    except FormError as exc:
        return _refuse(exc.code, **exc.params)
    changed = {key: value for key, value in new.items() if old[key] != value}
    if not changed:
        return _done(call)
    call.tx.execute(f"UPDATE im_sheets SET {', '.join(k + '=?' for k in changed)} WHERE character_id=?",
                    (*changed.values(), call.character))
    return _record(call, [Line(key, old[key], value, None) for key, value in changed.items()],
                   load="sundries" in changed)


def make(call, change):
    """Gear changes, or None when the change belongs elsewhere."""
    form = change.data.get("form") if change.kind == "edit" else None
    if change.fields:
        if form in gs.FORMS:
            return section_form(call, change, form)
        if form == "money":
            return money(call, change)
        return None
    data = change.data
    if change.kind == "remove" and data.get("section") not in gs.TABLES:
        return None
    handler = {"take": take, "reload": reload, "power": power, "wear": wear, "outer": outer, "roll": roll,
               "unroll": unroll, "remove": remove}.get(change.kind)
    if change.kind == "reload" and "section" not in data:
        data = dict(data, section="weapons")
    return handler(call, data) if handler else None


# --- History ------------------------------------------------------------------------------------------------------

# What the table sees of a gear change (posted, whether it came from a command or a button): a reload, a table roll,
# and every condition the load adds, holds or lets go. Taking, typing and fitting stay with the presser.
PUBLIC = ("reloaded", "recharged", "rolled", "unrolled", "condition", "load_held", "load_released", "load_unknown")


def tell_event(tx, owner, changes, *, public=False):
    """Lines for one gear event. With public, only what the table sees, or nothing."""
    if public:
        shown = [line for line in changes if line["key"] in PUBLIC]
        if not shown:
            return []
        # The load's total explains a condition; it is said with it.
        changes = [line for line in changes if line["key"] in PUBLIC or line["key"] in ("load", "about")]
    out = []
    about = next((item for item in changes if item["key"] in ("added", "removed", "about")), None)
    for line in changes:
        key, new = line["key"], line["new"]
        if key.startswith("suit_"):
            out.append(suit_text(line))
        elif key == "added":
            out.append(render("gear_added", section=render(f"gear_{line['asked']}_title"), name=escape_markdown(new),
                              id=line["row"]))
        elif key == "removed":
            out.append(render("gear_removed", section=render(f"gear_{line['asked']}_title"),
                              name=escape_markdown(line["old"]), id=line["row"]))
        elif key == "typed":
            out.append(render("gear_typed"))
        elif key in ("reloaded", "recharged"):
            out.append(render("gear_reloaded" if key == "reloaded" else "gear_recharged_done",
                              name=escape_markdown(about["new"]), id=line["row"], size=new,
                              spares=line["asked"]))
        elif key == "power":
            out.append(render("gear_now_on" if new else "gear_now_off", name=escape_markdown(line["asked"]),
                              id=line["row"]))
        elif key == "repaired":
            out.append(render("gear_repaired", name=escape_markdown(line["asked"]), id=line["row"]))
        elif key == "worn":
            out.append(render("gear_now_worn" if new else "gear_now_carried", name=escape_markdown(line["asked"]),
                              id=line["row"]))
        elif key == "outer":
            out.append(render("gear_now_over" if new else "gear_now_under", name=escape_markdown(line["asked"]),
                              id=line["row"]))
        elif key == "rolled":
            table = content().armoury["item_tables"].get(line["asked"])
            result = next((r for r in table["rows"] if r["min"] <= new <= r["max"]), None) if table else None
            out.append(render("gear_rolled", table=escape_markdown(line["asked"]), roll=new,
                              name=escape_markdown(about["new"]), id=line["row"]))
            if result:
                out += [f"**{escape_markdown(result['name'])}**", escape_markdown(result["effect"])]
                out += [render("gear_rolled_by_hand")] if table["once"] else []
        elif key == "unrolled":
            out.append(render("gear_unrolled", name=escape_markdown(about["new"]), id=line["row"],
                              result=escape_markdown(line["old"])))
        elif key == "load":
            out.append(render("gear_load", total=new, limit=line["asked"]) if line["asked"] is not None
                       else render("gear_load_unknown", total=new, which=escape_markdown(line["old"] or gs.missing_limit(tx, owner))))
        elif key == "condition":
            out.append(condition_line(line))
        elif key == "load_held":
            out.append(render("gear_load_held", name=escape_markdown(new)))
        elif key == "load_released":
            out.append(render("gear_load_released", name=escape_markdown(new)))
        elif key == "load_unknown":
            out.append(render("gear_load_kept", name=escape_markdown(new), which=escape_markdown(line["asked"])))
        elif key == "clamped":
            out.append(render("gear_clamped", old=line["old"], size=new))
        elif key == "field_waits":
            out.append(render("gear_field_waits", name=escape_markdown(new), other=escape_markdown(line["asked"])))
        elif key in gs.ROW_KEYS or key in gs.MONEY:
            out.append(render("sheet_changed", field=render("field_" + key),
                              row=f" #{line['row']}" if line["row"] else "", value=escape_markdown(str(new)) or "—"))
    if out:
        out[0] = render("wound_whose", name=sheet_name(tx, owner), line=out[0])
    return out or ([] if public else [render("action_saved")])
