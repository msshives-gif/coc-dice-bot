"""Translate record keys to installed boxes in both directions. No guessed field names."""
from dataclasses import dataclass, field
import json

from engine.forms import Omission
from engine.text.i18n import render
from engine.text.post_text import escape_lines as escape
from moshbot.content import content
from moshbot.form_map import CLASS_MARKS, SKIP
from moshbot.sheet_forms import mapping, limits


def label(key):
    return key.replace("_", " ").capitalize()


def report(notes):
    return "\n".join(render("pdf_note", box=escape(n.field), value=escape(n.value), why=render(n.reason))
                     for n in notes)


def number(value, low, high):
    raw = value.strip()
    if not raw.removeprefix("-").isdecimal() or len(raw) > 20 or not low <= int(raw) <= high:
        raise ValueError
    return int(raw)


def packed(rows):
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def unpack(value):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError
        return dict(pairs)
    result = json.loads(value, object_pairs_hook=unique)
    if not isinstance(result, list):
        raise ValueError
    return result


# These values share another printed area when they lack a dedicated box.
LOCATIONS = {"career": "pdf_equipment", "dr": "pdf_equipment", "debtors": "pdf_equipment",
             "contribution": "pdf_equipment", "thrusters": "pdf_design", "max_hull": "pdf_design",
             **dict.fromkeys(("output", "status", "notes", "upgrades", "mdmg", "aboard",
                              "transponder", "battle_base"), "pdf_detail")}
TITLES = dict(career="field_career", dr="field_dr", debtors="field_debtors", contribution="pdf_points",
              special="pdf_special", mdmg="pdf_hits", output="pdf_output", survived="field_survived")


def _title(key):
    if key.startswith("score:"):
        return content().scores[key[6:]]
    if key.startswith("skill:"):
        return content().skills[key[6:]]["name"]
    return render(TITLES[key]) if key in TITLES else label(key)


def _display(key, value):
    if key == "upgrades":
        return ", ".join(name for name, _ in unpack(value))
    if key == "transponder":
        return render("pdf_on" if value else "pdf_off")
    return "" if value is True else str(value)


def _location(kind, record, key):
    # A missing suit or account supplies placeholder zeros. Keep real zero settings.
    if kind == "character":
        if key == "notes" or (key == "dr" and not record.get("armour") and not record[key]):
            return None
        if key in ("debtors", "contribution") and not record.get("debtors") and not record[key]:
            return None
    if key == "upgrades" and record[key] == "[]":
        return None
    return LOCATIONS.get(key)


def export(kind, record):
    table = mapping(kind)
    remaining = dict(record)
    values, notes = {}, []
    for name, keys in table.bindings.items():
        widget = table.kinds[name]
        if widget in SKIP:
            continue
        if widget == "radio":
            key, = keys
            value = record.get("career") if key in CLASS_MARKS[1:] else remaining.pop(key, None)
            values[name] = next((state for state, code in table.choices[name].items() if code == str(value)), "")
            if value not in (None, "") and not values[name]:
                notes.append(Omission(_title(key), _display(key, value), "pdf_discord"))
            continue
        if widget == "check":
            values[name] = bool(remaining.pop(keys[0], False))
            continue
        lines = []
        for key in keys:
            value = remaining.pop(key, None)
            if value is None or value == "":
                continue
            text = str(value)
            if len(keys) > 1:
                text = label(key) + " = " + text
            if sum(len(line) + 1 for line in lines) + len(text) > limits().length:
                notes.append(Omission(_title(key), _display(key, value), "pdf_full"))
            else:
                lines.append(text)
                if len(keys) > 1 and (location := _location(kind, record, key)):
                    notes.append(Omission(_title(key), _display(key, value), location))
        values[name] = "\n".join(lines)
    for key, value in remaining.items():
        if value is not None and value != "" and value is not False:
            notes.append(Omission(_title(key), _display(key, value), "pdf_discord"))
    return values, notes


@dataclass
class Input:
    values: dict = field(default_factory=dict)
    boxes: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    extras: list = field(default_factory=list)
    disputed: set = field(default_factory=set)

    def skip(self, key, reason="pdf_invalid"):
        self.notes.append(Omission(self.boxes[key], str(self.values[key]), reason))

    def compare(self, key, expected):
        if key in self.values:
            self.skip(key, "pdf_agrees" if self.values[key] == str(expected) else "pdf_differs")


def parse(kind, raw):
    table = mapping(kind)
    data = Input()
    for name, keys in table.bindings.items():
        if table.kinds[name] in SKIP:
            data.notes.append(Omission(name, "", "pdf_excluded"))
            continue
        value = raw[name]
        if name in table.presets and value == table.presets[name]:
            data.notes.append(Omission(name, "", "pdf_sample"))
        if table.kinds[name] == "radio":
            if not value:
                data.notes.append(Omission(name, "", "pdf_empty_radio"))
                continue
            value = table.choices[name][value]
        elif isinstance(value, str) and not value.strip():
            continue
        if len(keys) == 1:
            key, = keys
            data.values[key] = value
            data.boxes[key] = name
        elif not keys:
            data.extras.append((name, value))
        else:
            allowed = {label(k).casefold(): k for k in keys}
            for line in value.splitlines():
                if not line.strip():
                    continue
                title, sep, text = line.partition("=")
                key = allowed.get(title.strip().casefold())
                if not key or not sep:
                    data.extras.append((name, line))
                elif not text.strip():
                    continue
                elif key in data.values or key in data.disputed:
                    if key in data.values:
                        data.skip(key)
                        del data.values[key]
                    data.disputed.add(key)
                    data.notes.append(Omission(name, line, "pdf_invalid"))
                else:
                    data.values[key] = text.removeprefix(" ")
                    data.boxes[key] = name + " · " + label(key)
    return data
