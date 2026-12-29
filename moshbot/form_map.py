"""Private bindings. Error paths identify only positions and public schema keys."""
from dataclasses import dataclass

from engine.storage.content import entries, fields, reference, require, text

CHARACTER = set("name career health max_health wounds max_wounds stress minimum notes conditions weapons "
                "armour ap dr credits debtors contribution survived".split())
SHIP = set("name model make jump class thrusters battle battle_base systems hull max_hull mdmg fuel max_fuel "
           "cores crew_capacity cryopods escape_pods hardpoints upgrade_slots captain cargo notes transponder "
           "status weapons upgrades aboard weapon_count upgrade_count output".split())
SKIP = ("group", "list", "omit_text", "omit_check")
KEYS = {"root.sheet_forms": "character ship",
        **{f"root.sheet_forms.{key}[]": "field kind keys" for key in ("character", "ship")}}


@dataclass(frozen=True)
class Map:
    kinds: dict
    bindings: dict

    def accepts(self, values):
        """A stored preview can outlive the installed edition of its form."""
        expected = {name: bool if kind == "check" else str
                    for name, kind in self.kinds.items() if kind not in SKIP}
        return expected.keys() == values.keys() and all(type(values[k]) is t for k, t in expected.items())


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


def validate(raw, book):
    forms = {}
    fields(raw, ("character", "ship"), "root.sheet_forms", indexed=True)
    for record, rows in raw.items():
        kinds, bindings, used = {}, {}, set()
        path = "root.sheet_forms." + record
        for i, row in enumerate(entries(rows, path, 128)):
            at = f"{path}[{i}]"
            fields(row, ("field", "kind", "keys"), at, required=("field", "kind"), indexed=True)
            name = text(row["field"], at + ".field")
            require(name not in kinds, at, "duplicate field")
            kind = kinds[name] = reference(row["kind"], ("text", "check", *SKIP), at, "unknown kind")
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
                require(not key.startswith("skill:") or kind == "check", where, "expected check box")
                used.add(key)
                keys.append(key)
            require(kind not in SKIP or not keys, at, "excluded fields cannot supply values")
            if kind == "check":
                require(len(keys) == 1 and (keys[0].startswith("skill:") or keys[0] == "transponder"),
                        at, "expected one flag")
            bindings[name] = tuple(keys)
        require("name" in used, path, "missing record name")
        forms[record] = Map(kinds, bindings)
    return forms
