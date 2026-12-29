"""Translate record keys to installed boxes in both directions. No guessed field names."""
from dataclasses import dataclass, field
import json

from engine.forms import Omission
from engine.text.i18n import render
from engine.text.post_text import escape_lines as escape
from moshbot.form_map import SKIP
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


def export(kind, record):
    table = mapping(kind)
    remaining = dict(record)
    values, notes = {}, []
    for name, keys in table.bindings.items():
        widget = table.kinds[name]
        if widget in SKIP:
            notes.append(Omission(name, "", "pdf_excluded"))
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
                notes.append(Omission(name, text, "pdf_room"))
            else:
                lines.append(text)
        values[name] = "\n".join(lines)
    for key, value in remaining.items():
        if value is not None and value != "" and value is not False:
            notes.append(Omission(key, str(value), "pdf_room"))
    return values, notes


@dataclass
class Input:
    values: dict = field(default_factory=dict)
    boxes: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    extras: list = field(default_factory=list)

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
        if isinstance(value, str) and not value.strip():
            continue
        if len(keys) == 1:
            key, = keys
            data.values[key] = value
            data.boxes[key] = name
        elif not keys:
            data.extras.append((name, value))
        else:
            allowed = {label(k).casefold(): k for k in keys}
            repeated = set()
            for line in value.splitlines():
                if not line.strip():
                    continue
                title, sep, text = line.partition("=")
                key = allowed.get(title.strip().casefold())
                if not key or not sep:
                    data.extras.append((name, line))
                elif not text.strip():
                    continue
                elif key in data.values or key in repeated:
                    if key in data.values:
                        data.skip(key)
                        del data.values[key]
                    repeated.add(key)
                    data.notes.append(Omission(name, line, "pdf_invalid"))
                else:
                    data.values[key] = text.removeprefix(" ")
                    data.boxes[key] = name + " · " + label(key)
    return data
