"""Write an allocated typed draft. Every populated box is consumed, compared or reported."""
import csv
import re

from engine.forms import Omission
from engine.table import audience
from engine.table.changes import InvalidEdit, edit_value
from engine.table.contracts import Change, Edit, Viewing
from engine.text.i18n import render
from imbot import changes, character_pdf, corruption, corruption_changes, form_map, gear_changes, gear_sheet
from imbot import sheet, standing, standing_changes, talent_changes
from imbot.content import content, find_name
from imbot.talent_content import choice_kind
from imbot.sheet_forms import FORMS, label


def _change(call, values, row=None):
    edits = tuple(Edit(k, "set", v, row) for k, v in values.items() if v != "")
    return Change("edit", call.character, edits, "")


def _number(text):
    return int(text) if text.isdecimal() and len(text) <= 19 else None


def _line(text):
    return " / ".join(text.splitlines())


class Import:
    def __init__(self, call, raw):
        self.call = call
        self.table = FORMS.mapping("character")
        self.data = {k: raw[f].strip() for k, f in self.table.names.items()}
        self.notes = []
        self.history = False
        self.warnings = []

    def note(self, key, value, reason="sheetpdf_invalid"):
        self.notes.append(Omission(label(key), value, reason))

    def edit(self, **values):
        return changes.make_change(self.call, _change(self.call, values)).status == "done"

    def take(self, key):
        return self.data.pop(key, "")

    def rows(self, group):
        for i in range(1, form_map.ROWS[group][0] + 1):
            keys = form_map.row_keys(group, i)
            row = {k.split(":")[-1]: self.take(k) for k in keys}
            if any(row.values()):
                yield f"{group}:{i}", row

    def reject(self, key, row):
        for column, value in row.items():
            if value:
                self.note(key + ":" + column, value, "sheetpdf_row")

    def scores(self):
        # Validate independently, then write once. A full sheet settles its load once too.
        valid = {}
        items = sheet.read_values(self.call.tx, self.call.character, None, None, "private", "edit")
        bounds = {v.key: v for v in items.items}
        for code in content().characteristics:
            start, paid = self.take("start:" + code), self.take("paid:" + code)
            if not start and not paid:
                continue
            base, count = _number(start), _number(paid or "0")
            key = "stat:" + code
            try:
                if base is None or count is None:
                    raise InvalidEdit(key)
                edit_value(Edit(key, "set", base+count), bounds[key], warnings=self.warnings, label=code)
            except InvalidEdit:
                if start:
                    self.note("start:" + code, start)
                if paid:
                    self.note("paid:" + code, paid)
            else:
                valid[key] = str(base + count)
                self.history |= count > 0
        for skill in content().skills:
            key = "steps:" + skill
            if value := self.take(key):
                try:
                    count = edit_value(Edit(key, "set", value), bounds[key])
                except InvalidEdit:
                    self.note(key, value)
                else:
                    self.history |= count > 0
                    valid[key] = value
        if valid and not self.edit(**valid):
            for key, value in valid.items():
                self.note(key, value)

    def special(self):
        for key, row in self.rows("special"):
            skill = row["skill"]
            name = row["name"]
            wrapped = skill and name.casefold().startswith(skill.casefold() + " (") and name.endswith(")")
            if wrapped:
                name = name[len(skill)+2:-1]
            name, _, subject = name.partition(" · ")
            if wrapped:
                name, subject = (re.sub(r"\\([\\·])", r"\1", part) for part in (name, subject))
            if not name or not skill or subject == "-" or not self.edit(
                    skill=skill, specialisation=name, subject=subject, advances=row["advances"] or "0"):
                self.reject(key, row)
                continue
            self.history |= bool(int(row["advances"] or "0"))
            value = row["total"]
            if value:
                readings = sheet.read_values(self.call.tx, self.call.character, ("rating",), None, "private", "show")
                if not readings.items or str(readings.items[-1].now) != value:
                    self.note(key + ":total", value, "sheetpdf_compare")

    def relationships(self):
        for key, row in self.rows("standing"):
            faction = row["faction"]
            if not faction or not (row["rating"] or row["contacts"]):
                self.reject(key, row)
                continue
            saved = False
            if row["rating"]:
                change = _change(self.call, dict(standing_faction=faction, standing_rating=row["rating"]))
                saved = standing_changes.edit(self.call, change).status == "done"
            if row["contacts"]:
                try:
                    contacts = next(csv.reader([row["contacts"]], strict=True, skipinitialspace=True))
                except csv.Error:
                    if saved:
                        self.note(key + ":contacts", row["contacts"])
                    else:
                        self.reject(key, row)
                    continue
            else:
                contacts = []
            if row["rating"] and not saved:
                self.note(key + ":rating", row["rating"])
                self.note(key + ":faction", faction)
            for contact in contacts:
                parts = re.fullmatch(r"(.+?)(?: \(([+-]\d+)\))?(?: \[\+(\d+)\])?", contact.strip())
                if parts:
                    name, rating, temporary = parts.groups()
                    name = re.sub(r"\\([\\(\[])", r"\1", name)
                    values = dict(zip(standing.FIELDS, (faction, name, rating or "", temporary or "")))
                    result = standing_changes.edit(self.call, _change(self.call, values), unrated=rating is None)
                    if result.status == "done":
                        continue
                self.note(key + ":contacts", faction + " · " + contact, "sheetpdf_contact")

    def talents(self):
        legacy = ""
        recorded = False
        for key, row in self.rows("talent"):
            if row["effect"]:
                self.data[key + ":effect"] = row["effect"]
            value = row["name"]
            if not value:
                continue
            name, option, subject = (value.split(" · ", 2) + ["", ""])[:3]
            entry = content().talents.names.get(name.casefold())
            if entry:
                taking = 1 + self.call.tx.execute(
                    "SELECT count(*) FROM im_talents WHERE character_id=? AND entry=?",
                    (self.call.character, entry)).fetchone()[0]
                if choice_kind(content().talents.entries[entry], taking) == "subject" and not subject:
                    subject, option = option, ""
                # As with a converted legacy note, don't roll or award acquisition bonuses twice.
                result = talent_changes.take(self.call, entry, option=option, subject=subject, existing=True)
                if result.status == "done":
                    recorded = True
                    continue
            proposed = (legacy + "; " + _line(value)) if legacy else _line(value)
            if len(proposed) <= 400 and proposed.isprintable():
                legacy = proposed
                self.note(key + ":name", value, "sheetpdf_talent")
            else:
                self.note(key + ":name", value)
        if recorded:
            self.note("talent", "", "talent_recorded")
        if legacy:
            self.edit(talents=legacy)

    def afflictions(self):
        chart = corruption.chart()
        for name in self.take("afflictions").splitlines():
            if not name.strip():
                continue
            entry = chart.get(corruption.canonical(name.strip()))
            if entry:
                change = _change(self.call, dict(zip(corruption.FIELDS, entry[:3])))
                if corruption_changes.manual(self.call, change).status == "done":
                    continue
            self.note("afflictions", name)

    def criticals(self):
        for key, row in self.rows("critical"):
            location = find_name(content().hit_locations, row["location"])
            parts = row["effect"].rsplit(" · ", 2)
            if location and len(parts) == 3 and (level := _number(parts[1])):
                table = content().hit_locations[location]["table"]
                entry = content().critical_for(table, level)["id"]
                treated = parts[2] == render("answer_yes")
                if row["effect"] == character_pdf.critical_text(entry, level, treated) and self.edit(
                        cw_location=location, cw_severity=parts[1], cw_treated=parts[2]):
                    continue
            self.reject(key, row)

    def equipment(self):
        for group in gear_changes.CREATES:
            for key, row in self.rows(group):
                if not row["name"]:
                    self.reject(key, row)
                    continue
                if group == "item":
                    match = re.fullmatch(r"(.+) ×(\d+) \[(\d+)\]", row["name"])
                    values = dict(zip(gear_sheet.ITEM, match.groups() if match else (row["name"],)))
                elif group == "weapon":
                    keys = ("w_name", "w_skill", "w_damage", "w_range", "w_magazine", "w_encumbrance", "w_traits")
                    test = row.pop("test")
                    values = dict(zip(keys, row.values(), strict=True))
                    if match := re.fullmatch(r"(.+) ×(\d+)", row["name"]):
                        values["w_name"], values["w_quantity"] = match.groups()
                else:
                    values = dict(zip(gear_sheet.ARMOUR, row.values(), strict=True))
                if not gear_changes.import_row(self.call, group, values):
                    self.reject(key, row)
                    if group == "weapon" and test:
                        self.note(key + ":test", test, "sheetpdf_row")
                elif group == "weapon" and test:
                    self.compare_weapon(key, test)

    def compare_weapon(self, key, test):
        n = self.call.character
        row = gear_sheet.weapons(self.call.tx, n)[-1]
        items = sheet.read_values(self.call.tx, n, None, None, "private", "show").items
        if str(character_pdf.weapon_target(items, row)) != test:
            self.note(key + ":test", test, "sheetpdf_compare")

    def personal(self):
        text = _line(self.take("notes"))
        if len(text) > 400 or not text.isprintable():
            self.note("notes", text)
            text = ""
        for key in list(self.data):
            if key not in (*form_map.STORY, *form_map.MANUAL) and not key.startswith(("power:", "talent:")):
                continue
            if value := self.take(key):
                line = label(key) + " · " + _line(value)
                proposed = text + " | " + line if text else line
                if len(proposed) <= 400 and proposed.isprintable():
                    text = proposed
                    self.note(key, value, "sheetpdf_saved")
                else:
                    self.note(key, value, "sheetpdf_full")
        if text:
            self.edit(notes=text)

    def save(self):
        self.take("name")  # Already checked and allocated by the shared command.
        self.scores()
        self.special()
        self.talents()
        self.relationships()
        self.afflictions()
        self.equipment()
        self.criticals()
        self.personal()
        for key in ("dominant_hand", "wounds"):
            if (value := self.take(key)) and not self.edit(**{key: value}):
                self.note(key, value)
        total, now = self.take("fate_total"), self.take("fate_now")
        if total or now:
            ceiling = _number(total) if total else content().starting_fate
            if (ceiling is None or now and (_number(now) is None or int(now) > ceiling)
                    or not self.edit(fate_total=total, fate_now=now)):
                for key, value in (("fate_total", total), ("fate_now", now)):
                    if value:
                        self.note(key, value)
        if self.history:
            self.note("advances", "", "sheetpdf_history")
        for key, reason in (("xp_free", "xp"), ("xp_spent", "xp"), ("corruption", "corr"), ("patron", "link")):
            value = self.take(key)
            if value and (key == "patron" or _number(value) != 0):
                self.note(key, value, "sheetpdf_" + reason)
        viewer = Viewing(self.call.actor, self.call.character, access=audience.EDIT)
        _, actual, _ = character_pdf.projection(self.call.tx, self.call.character, viewer, self.table)
        for key, value in self.data.items():
            field = self.table.names[key]
            if value and value != self.table.presets.get(field) and actual[field] != value:
                self.note(key, value, "sheetpdf_compare")
        return self.notes
