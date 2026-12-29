"""Private bindings. Error paths identify only positions and public schema keys."""
from dataclasses import dataclass

from engine.storage.content import entries, fields, reference, require, text

CLASS_MARKS = ("career", "class_skills", "class_response")
TRACK = tuple(f"damage:{i}" for i in range(1, 10))
CHARACTER = set("name study duration health max_health wounds max_wounds stress minimum notes conditions weapons "
                "armour ap dr credits debtors contribution survived".split()).union(CLASS_MARKS)
SHIP = set("name model make jump class thrusters battle battle_base systems hull max_hull mdmg fuel max_fuel "
           "cores crew_capacity cryopods escape_pods hardpoints upgrade_slots captain cargo notes transponder "
           "minor_repairs major_repairs status weapons upgrades aboard weapon_count upgrade_count output crew_count battle_total".split()).union(TRACK)
SKIP = ("group", "list", "omit_text", "omit_check")
KEYS = {"root.sheet_forms": "character ship",
        **{f"root.sheet_forms.{key}[]": "field kind keys choices preset" for key in ("character", "ship")},
        **{f"root.sheet_forms.{key}[].choices[]": "state value" for key in ("character", "ship")}}


@dataclass(frozen=True)
class Map:
    kinds: dict
    bindings: dict
    presets: dict
    choices: dict

    @property
    def options(self):
        return dict(presets=tuple(self.presets.items()),
                    radios=tuple((field, tuple(states)) for field, states in self.choices.items()))

    def bound(self, key):
        return any(key in keys for keys in self.bindings.values())

    def accepts(self, values):
        """A stored preview can outlive the installed edition of its form."""
        expected = {name: bool if kind == "check" else str
                    for name, kind in self.kinds.items() if kind not in SKIP}
        return (expected.keys() == values.keys() and all(type(values[k]) is t for k, t in expected.items())
                and all(not values[k] or values[k] in choices for k, choices in self.choices.items()))


def _code(value, choices, path):
    if value in choices:
        return value
    # A publisher's label can stand in for a local code, but only with a unique match.
    def folded(s):
        return "".join(ch for ch in s.casefold() if ch.isalnum())
    found = [code for code, row in choices.items()
             if folded(row if isinstance(row, str) else row["name"]) == folded(value)]
    require(len(found) == 1, path, "unknown or ambiguous code")
    return found[0]


def _choices(row, keys, book, at):
    require(len(keys) == 1 and keys[0] in (*CLASS_MARKS, "transponder"), at, "expected one choice key")
    allowed = {"0", "1"} if keys[0] == "transponder" else set(book.classes)
    choices = {}
    for i, choice in enumerate(entries(row.get("choices"), at + ".choices", 64)):
        where = f"{at}.choices[{i}]"
        fields(choice, ("state", "value"), where, required=("state", "value"), indexed=True)
        state = text(choice["state"], where)
        require(state.startswith("/") and state not in choices and state != "/Off", where, "invalid button state")
        value = reference(choice["value"], allowed, where, "unknown value")
        require(value not in choices.values(), where, "repeated choice")
        choices[state] = value
    require(len(choices) >= 2 and set(choices.values()) == allowed, at, "incomplete choices")
    return choices


def _preset(row, choices, at):
    value = row["preset"]
    kind = row["kind"]
    if kind == "text":
        # Whitespace is part of the original PDF value, including trailing spaces.
        require(isinstance(value, str) and 0 < len(value) <= 2048 and value.isprintable(),
                at, "expected printable preset text")
        return value
    if kind == "radio":
        return reference(value, choices, at, "unknown preset choice")
    require(kind == "check" and value is True, at, "expected a checked box")
    return value


def validate(raw, book):
    forms = {}
    fields(raw, ("character", "ship"), "root.sheet_forms", indexed=True)
    for record, rows in raw.items():
        kinds, bindings, used = {}, {}, set()
        presets, radios = {}, {}
        path = "root.sheet_forms." + record
        for i, row in enumerate(entries(rows, path, 128)):
            at = f"{path}[{i}]"
            fields(row, ("field", "kind", "keys", "choices", "preset"), at, required=("field", "kind"), indexed=True)
            name = text(row["field"], at + ".field")
            require(name not in kinds, at, "duplicate field")
            kind = kinds[name] = reference(row["kind"], ("text", "check", "radio", *SKIP), at, "unknown kind")
            keys = []
            for j, key in enumerate(entries(row.get("keys", []), at + ".keys", 32, empty=True)):
                where = f"{at}.keys[{j}]"
                prefix, _, value = text(key, where).partition(":")
                if record == "character" and prefix in ("score", "skill"):
                    choices = book.scores if prefix == "score" else book.skills
                    key = prefix + ":" + _code(value, choices, where)
                else:
                    reference(key, CHARACTER if record == "character" else SHIP, where, "unknown record key")
                require(key not in used, where, "duplicate record key")
                require(not key.startswith(("skill:", "damage:")) or kind == "check", where, "expected check box")
                require(key not in CLASS_MARKS[1:] or kind == "radio", where, "expected class buttons")
                used.add(key)
                keys.append(key)
            require(kind not in SKIP or not keys, at, "excluded fields cannot supply values")
            if kind == "check":
                require(len(keys) == 1 and (keys[0].startswith(("skill:", "damage:")) or keys[0] == "transponder"),
                        at, "expected one flag")
            if kind == "radio":
                radios[name] = _choices(row, keys, book, at)
            else:
                require("choices" not in row, at, "only radio buttons have choices")
            if "preset" in row:
                presets[name] = _preset(row, radios.get(name), at + ".preset")
            bindings[name] = tuple(keys)
        require("name" in used, path, "missing record name")
        if used.intersection(TRACK):
            require(used.issuperset((*TRACK, "mdmg")), path, "incomplete damage track or missing exact total")
        if used.intersection(CLASS_MARKS[1:]):
            require("career" in used, path, "missing class")
        forms[record] = Map(kinds, bindings, presets, radios)
    return forms
