"""Project a private character copy through the ordinary sheet readers."""
from collections import defaultdict
from dataclasses import replace
import csv
from io import StringIO
import re

from engine.errors import InvalidState
from engine.forms import Omission, mapped
from engine.table import audience
from engine.table.outcomes import sheet_done
from engine.text.i18n import Msg, render
from imbot import combatants, corruption, creation, details, form_map, gear, gear_sheet, party_pdf, patrons
from imbot import sheet, standing, talents
from imbot.content import content
from imbot.sheet_forms import FORMS, label


def report(notes):
    return mapped.report(notes, "sheetpdf_note", trim=True)


def _story(tx, n, out):
    if not tx.execute("SELECT 1 FROM im_creation WHERE character_id=?", (n,)).fetchone():
        return
    steps = creation.records(tx, n)
    for step in ("origin", "faction", "role"):
        choice = steps.get(step, {}).get("choice")
        if choice:
            out[step] = content().creation[step + "s"].get(choice, {}).get("name")
    story = details.values(tx, n, "story")
    for key, parts in dict(age="age", eyes="eyes", height="height", features="feature", connections="bond",
                           divination="omen", goals="short long", hair="colour style").items():
        out[key] = " · ".join(story[p] for p in parts.split() if story.get(p))


def special_text(parts):
    # Escape both literal dots and the escape character, leaving just the structural separator.
    def quote(value):
        return value.replace("\\", "\\\\").replace("·", "\\·")

    return sheet.special_label(parts["skill"], quote(parts["name"]), quote(parts["subject"]))


def _standing(tx, n, note):
    book = standing.Book(tx, n)
    for key, faction in book.names.items():
        contacts = []
        for row in book.contacts.get(key, ()):
            suffix = f" ({row.rating:+})" if row.rating is not None else ""
            if row.temporary:
                suffix += f" [+{row.temporary}]"
            # Quote a literal suffix so a name like "Wing (+1)" does not gain a rating.
            name = row.contact.replace("\\", "\\\\").replace(" (", " \\(").replace(" [", " \\[")
            contacts.append(name + suffix)
        text = StringIO()
        csv.writer(text, lineterminator="").writerow(contacts)
        base = book.base[key].rating if key in book.base else 0
        total = book.total(key)
        grant = book.bonus.get(key, 0)
        if total != base:
            note("standing", render("sheetpdf_grant" if grant else "sheetpdf_capped",
                                    faction=faction, base=base, grant=grant, total=total),
                 "sheetpdf_play")
        yield faction, base if key in book.base or grant else None, text.getvalue()


def weapon_target(items, row):
    skills = {v.key[6:]: v.now for v in items if v.key.startswith("skill:")}
    targets = {(v.parts["skill"], v.parts["name"]): v.now for v in items
               if v.key == "rating" and not v.parts["subject"]}
    return targets.get((row["skill"], row["specialisation"]), skills.get(row["skill"]))


def _setting(key, value):
    return render(key) + " " + (render("sheetpdf_none") if value is None or value == "" else str(value))


def _weapon_profile(row, stats, effects, data):
    profile = gear.profile(row, stats, data, effects)
    if profile.damage != row["damage"] or row["bonus"]:
        yield _setting("field_w_damage", profile.damage)
    if profile.blank:
        yield render("gear_damage_blank", name=content().characteristics[profile.blank])
    for key in ("range", "magazine", "encumbrance"):
        if getattr(profile, key) != row[key]:
            yield _setting("field_w_" + key, getattr(profile, key))
    if profile.sl:
        yield render("gear_sl", sl=f"{profile.sl:+}")
    if profile.traits != tuple(row["traits"]):
        yield _setting("field_w_traits", ", ".join(profile.traits))


def _armour_profile(row, data):
    if row["armour"] is not None and row["worn"]:
        for place, cover in gear.by_location([row], content().hit_locations, data).items():
            if cover.pieces and cover.total != row["armour"]:
                yield f"{place} {cover.total}"
    traits = gear.armour_traits(row, data)
    if list(traits) != list(row["traits"]):
        yield _setting("field_a_traits", ", ".join(traits))


def _gear(tx, n, items, add, note, owner):
    stored = {(v.key, v.row): v.now for v in items if v.row is not None}
    data = gear_sheet.armoury()
    stats, effects = gear_sheet.scores(tx, n), gear_sheet.benefits(tx, n)
    armour = gear_sheet.armour(tx, n)
    field_taken = False
    for group, rows in (("weapon", gear_sheet.weapons(tx, n)), ("armour", armour), ("item", gear_sheet.items(tx, n))):
        for index, row in enumerate(rows, 1):
            number = row[("gear" if group == "item" else group) + "_id"]
            key = f"{group}:{index}"
            name = row["name"]
            settings, profile = [], []
            section = {"weapon": "weapons", "armour": "armour", "item": "gear"}[group]
            matches = gear_sheet.import_matches(section, name)
            default = matches[0][1] if len(matches) == 1 else {}
            if group == "weapon":
                # Only editable values enter the sheet. A profile may already include several modifiers.
                title = name + f' ×{row["quantity"]}' if row["quantity"] != 1 or re.search(r" ×\d+$", name) else name
                columns = ("w_damage", "w_range", "w_magazine", "w_encumbrance", "w_traits")
                add(group, title, stored["w_skill", number], weapon_target(items, row),
                    *(stored[col, number] for col in columns))
                # A new magazine starts full. Increasing an existing capacity keeps the old load.
                expected = dict(type=default.get("type", ""), qualities=list(default.get("qualities", ())),
                                modifications=[], ammunition=default.get("ammunition", ""),
                                spares=gear_sheet.starting_spares(default))
                base = row | expected
                loaded = gear.profile(base, {}, data).magazine
                if loaded is not None and default.get("magazine") is not None:
                    loaded = min(loaded, gear.profile(base | {"magazine": default["magazine"]}, {}, data).magazine)
                expected["loaded"] = loaded
                for field, value in expected.items():
                    if row[field] != value:
                        settings.append(_setting("field_w_" + field, stored["w_" + field, number]))
                if row["rolled"]:
                    settings.append(_setting("sheetpdf_roll", row["rolled"]))
                if not row["powered"]:
                    settings.append(render("gear_powered_off"))
                profile = list(_weapon_profile(row, stats, effects, data))
            elif group == "armour":
                add(group, *(stored[col, number] for col in gear_sheet.ARMOUR))
                if not row["worn"]:
                    settings.append(render("gear_carried", weight=gear.weight(row, data)))
                for col in ("a_qualities", "a_rend"):
                    if value := stored[col, number]:
                        settings.append(_setting("field_" + col, value))
                if (row["protection"], row["overload"]) != (default.get("protection", ""), default.get("overload")):
                    settings.append(_setting("field_a_field", stored["a_field", number]))
                if row["type"] != default.get("type", ""):
                    settings.append(_setting("field_w_type", row["type"]))
                if row["outer"]:
                    settings.append(render("gear_outer"))
                powered = not (field_taken and default.get("protection"))
                if default.get("protection"):
                    field_taken = True
                if row["collapsed"] or row["powered"] != powered:
                    state = "gear_collapsed" if row["collapsed"] else "gear_on" if row["powered"] else "gear_off"
                    settings.append(_setting("sheetpdf_power", render(state)))
                profile = list(_armour_profile(row, data))
            else:
                add(group, f'{name} ×{row["quantity"]} [{row["encumbrance"]}]')
                adds = default.get("limit", 0)
                if row["worn"] != bool(adds):
                    settings.append(render("gear_worn" if row["worn"] else "gear_carried", weight=gear.item_weight(row)))
                if row["adds"] != adds:
                    settings.append(render("gear_adds", value=row["adds"]))
            if settings:
                note(key, " · ".join([name, *settings]), "sheetpdf_gear")
            if profile:
                note(key, " · ".join([name, *profile]), "sheetpdf_play")
            if owner and row["note"]:
                note(key, row["note"])
    for where, cover in gear.by_location(armour, content().hit_locations, data).items():
        if cover.pieces:
            yield "area:" + where, cover.total
    load = gear_sheet.load(tx, n)
    yield "load", load.total
    yield "limit", load.limit


def critical_text(entry, level, treated):
    return render("sheetpdf_critical", name=content().critical_wounds[entry]["name"], severity=level,
                  treated=render("answer_yes" if treated else "answer_no"))


def projection(tx, n, viewer, table):
    owner = viewer.access != audience.VIEW
    items = sheet.read_values(tx, n, None, viewer, "private", "show").items
    fixed = {v.key: v.now for v in items if v.row is None}
    out = {k: fixed[k] for k in ("name", "dominant_hand", "fate_now", "fate_total", "wounds", "xp_spent")}
    notes, counts = [], defaultdict(int)

    def note(key, value, reason="sheetpdf_only"):
        notes.append(Omission(label(key), str(value), reason))

    def add(group, *values):
        counts[group] += 1
        i = counts[group]
        if i > form_map.ROWS[group][0]:
            note(f"{group}:{i}", " · ".join(str(v) for v in values if v is not None and v != ""), "sheetpdf_extra")
        else:
            out.update(zip(form_map.row_keys(group, i), values, strict=True))

    if owner:
        out["notes"] = fixed["notes"]
        if fixed["notes"]:
            note("notes", "", "sheetpdf_owner")
        if fixed["talents"]:
            note("talents", fixed["talents"])
    for k in ("solars", "sundries", "fate_extra"):
        if fixed[k]:
            note(k, fixed[k])
    _story(tx, n, out)
    out["xp_free"] = fixed["xp_earned"] - fixed["xp_spent"]
    paid = dict(tx.execute("SELECT target,bought FROM im_advances WHERE character_id=?", (n,)))
    for v in items:
        if v.key.startswith("stat:") and v.now is not None:
            code = v.key[5:]
            count = paid.get(v.key, 0)
            out["start:" + code], out["paid:" + code], out[v.key] = v.now - count, count, v.now
        elif v.key.startswith("skill:"):
            skill = v.key[6:]
            out["base:" + skill], out["steps:" + skill] = v.parts["score"], v.parts["advances"]
            out["ref:" + skill] = out[v.key] = v.now
        elif v.key == "rating":
            p = v.parts
            add("special", special_text(p),
                p["skill"], p["advances"], v.now)
    facts = sheet.derived(tx, n)
    out.update(maximum=facts["maximum"], initiative=facts["initiative"])
    for _, where, level, entry, treated, memo in sheet.criticals(tx, n):
        add("critical", where, critical_text(entry, level, treated))
        if owner and memo:
            note("critical", memo)
    for _, name, grade, *_ in sheet.conditions(tx, n):
        note("conditions", sheet.condition_label(name, grade))
    for row in _standing(tx, n, note):
        add("standing", *row)
    for row in talents.rows(tx, n):
        add("talent", talents.label(row), "")
    if counts["talent"]:
        note("talent", "", "sheetpdf_no_history")
    track = corruption.read(tx, n)
    out["corruption"] = track.total
    out["afflictions"] = "\n".join(r[2] for r in track.all_entries())
    if link := patrons.sheet_link(tx, n, viewer.channel):
        out["patron"] = party_pdf.patron(tx, link[0])
    out.update(_gear(tx, n, items, add, note, owner))
    note("warp_now", "", "sheetpdf_manual")
    length = FORMS.limits().length
    for key, field in table.names.items():
        # An empty input to the form's sum shows zero after a viewer recalculates.
        if out.get(key) is None and key.startswith(("stat:", "base:", "ref:")) and table.presets.get(field) == "0":
            out[key] = 0
        if isinstance(out.get(key), str) and len(out[key]) > length:
            note(key, out.pop(key), "sheetpdf_extra")
    return out["name"], table.fill(out), notes


def values(tx, n, viewer):
    if combatants.card(tx, n):
        raise InvalidState(Msg("sheetpdf_card"))
    return projection(tx, n, viewer, FORMS.mapping("character"))


def draft(call, raw):
    from imbot.pdf_import import Import
    from engine.table.exceptions_log import warning
    reader = Import(call, raw)
    notes = reader.save()
    if issue := warning(call, reader.warnings):
        return issue
    return replace(sheet_done(call.character), redraw=(f"edit:{call.character}",),
                   detail=Msg("sheetpdf_created", sheet=call.character, notes=report(notes)))
