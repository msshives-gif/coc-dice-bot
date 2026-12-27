"""The armoury lists of the installation file: weapons, armour, gear and what changes them.

Each list is checked here so that startup names the file and the fault. Ids are stored on sheets.
"""
from __future__ import annotations

import re

KEYS = ("availability", "ranges", "traits", "qualities", "weapon_types", "weapons", "ammunition", "modifications",
        "armour_areas", "armour_types", "armour", "force_fields", "gear", "item_tables", "encumbrance", "trait_roles",
        "gear_notes")
# What the bot itself does with a trait, by the trait's name in the file.
# Armour that adds to one other piece (p. 125); a shield's rating (p. 142); what lowers armour where it wounds (p. 125).
ROLES = {"stacks": "none", "shield": "rating", "rend": "rating"}
NOTES = ("fitting", "field")  # shown where they matter: fitting a modification (p. 137), a field failing (p. 142)
CATEGORIES = 25  # the picker's category select holds 25 options
FIELDS = {
    "traits": {"name", "takes", "summary"},
    "qualities": {"name", "flaw", "sl", "armour", "encumbrance", "weapon_trait", "loses", "summary", "repeats"},
    "weapon_types": {"name", "group", "powered", "traits", "note"},
    "weapons": {"id", "name", "type", "skill", "specialisation", "damage", "bonus", "range", "magazine",
                "encumbrance", "cost", "magazine_cost", "availability", "traits", "table", "note", "qualities",
                "reload", "ammunition", "fires", "also"},
    "ammunition": {"id", "name", "damage", "range", "magazine", "traits", "removes", "types", "excludes", "needs",
                   "cost", "availability", "note"},
    "removes": {"trait", "weapons"},
    "modifications": {"id", "name", "kind", "sl", "range_steps", "magazine_multiplier", "encumbrance", "traits",
                      "removes", "raises", "cost", "availability", "fits", "note", "groups", "types", "needs",
                      "without", "discretion"},
    "raises": {"trait", "by"},
    "armour_areas": {"name", "locations"},
    "armour_types": {"name", "powered", "note", "strength"},
    "armour": {"id", "name", "type", "areas", "armour", "worn", "carried", "cost", "availability", "traits", "note"},
    "force_fields": {"id", "name", "protection", "overload", "encumbrance", "cost", "availability", "note"},
    "gear": {"id", "name", "category", "encumbrance", "cost", "availability", "limit", "note"},
    "item_tables": {"name", "die", "rows", "once"},
    "rows": {"min", "max", "name", "effect"},
}
TAKES = ("none", "rating", "condition", "range")
GROUPS = ("melee", "ranged", "explosive")
KINDS = ("sight", "combat", "support")
TRAIT = re.compile(r"(.+?)(?: \((.+)\))?")
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")
DICE = re.compile(r"([1-9][0-9]?)d([1-9][0-9]{0,2})(?:\+([1-9][0-9]{0,2}))?")
NUMBER_LIMIT = 10**9


class Checker:
    """The shared checks of content.py, handed in so that both modules report faults the same way."""

    def __init__(self, require, text, optional, integer, boolean, listed, known, named, member, reference):
        self.require, self.text, self.optional = require, text, optional
        self.integer, self.boolean, self.list, self.known, self.named = integer, boolean, listed, known, named
        self.member, self.reference = member, reference

    def number(self, value, field, low=0, empty=False):
        if empty and value is None:
            return None
        self.require(type(value) is int and low <= value <= NUMBER_LIMIT, field,
                     f"expected a whole number from {low}" + (", or null" if empty else ""))
        return value

    def signed(self, value, field):
        self.require(type(value) is int and abs(value) <= 100, field, "expected a whole number from -100 to 100")
        return value

    def choice(self, value, field, choices, empty=False):
        self.require(self.member(value, choices) or (empty and value == ""), field,
                     "expected one of " + ", ".join(map(str, choices)) + (", or empty text" if empty else ""))
        return value

    def names(self, value, field, choices, empty=True):
        self.list(value, field, empty=empty)
        for i, name in enumerate(value):
            self.choice(name, f"{field}[{i}]", choices)
        self.require(len(set(value)) == len(value), field, "duplicate entry")
        return value


def parse_trait(text):
    """A trait as written, "Name" or "Name (parameter)", split into its name and parameter."""
    found = TRAIT.fullmatch(text)
    return (found[1], found[2] or "") if found else ("", "")


def trait_problem(text, traits, conditions, ranges):
    """Why this trait text is not a trait of the file, or "" when it is."""
    name, parameter = parse_trait(text.strip())
    row = traits.get(name.casefold())
    if row is None:
        return "unknown trait"
    takes = row["takes"]
    if takes == "none":
        return "takes no parameter" if parameter else ""
    if not parameter:
        return "needs a parameter"
    if takes == "rating":
        return "" if parameter.isdecimal() and parameter.isascii() and 0 < int(parameter) <= 100 else "expected a rating 1–100"
    if takes == "condition":
        return "" if parameter.casefold() in {c.casefold() for c in conditions} else "expected a condition"
    return "" if parameter.casefold() in {r.casefold() for r in ranges} else "expected a range"


def validate(data, check, stats, skills, conditions, locations):
    """The armoury lists, keyed for the game (pp. 118–145; PG 76–93)."""
    # A file made before these lists existed is the wrong version for this code: say that, not just the first key.
    check.require(any(key in data for key in KEYS), "armoury",
                  "no weapons, armour or gear lists: this file is for an earlier version of the bot")
    out = {}
    for key in ("availability", "ranges"):
        values = check.list(data.get(key), key)
        for i, value in enumerate(values):
            check.text(value, f"{key}[{i}]", 32)
        check.require(len({v.casefold() for v in values}) == len(values) and len(values) <= 25, key,
                      "expected up to 25 different names")
        out[key] = tuple(values)
    availability, ranges = out["availability"], out["ranges"]

    traits = {}
    for row, field in check.named(data, "traits", width=32):
        check.choice(row.get("takes"), field+"takes", TAKES)
        check.text(row.get("summary"), field+"summary", 300)
        traits[row["name"].casefold()] = row
    out["traits"] = {row["name"]: row for row in traits.values()}

    def trait_list(value, field):
        check.list(value, field, empty=True)
        seen = set()
        for i, text in enumerate(value):
            check.text(text, f"{field}[{i}]", 60)
            problem = trait_problem(text, traits, conditions, ranges)
            check.require(not problem, f"{field}[{i}]", problem)
            name, parameter = parse_trait(text)
            same = name.casefold() if traits[name.casefold()]["takes"] == "rating" else text.casefold()
            check.require(same not in seen, f"{field}[{i}]", "duplicate trait")
            seen.add(same)
        return value

    def trait_name(value, field, empty=True):
        check.require((empty and value == "") or (isinstance(value, str) and value.casefold() in traits), field,
                      "expected a trait name" + (" or empty text" if empty else ""))
        return value

    qualities = {}
    for row, field in check.named(data, "qualities", width=32):
        check.boolean(row.get("flaw"), field+"flaw")
        for name in ("sl", "armour", "encumbrance"):
            check.signed(row.get(name), field+name)
        if row.get("weapon_trait"):
            trait_list([row["weapon_trait"]], field+"weapon_trait")
        else:
            check.require(row.get("weapon_trait") == "", field+"weapon_trait", "expected a trait or empty text")
        trait_name(row.get("loses"), field+"loses")
        check.text(row.get("summary"), field+"summary", 300)
        check.boolean(row.get("repeats"), field+"repeats")
        qualities[row["name"]] = row
    out["qualities"] = qualities

    types = {}
    for row, field in check.named(data, "weapon_types", width=32):
        check.choice(row.get("group"), field+"group", GROUPS)
        check.boolean(row.get("powered"), field+"powered")
        check.list(row.get("traits"), field+"traits", empty=True)
        for i, name in enumerate(row["traits"]):
            trait_name(name, f"{field}traits[{i}]", empty=False)
        check.optional(row.get("note"), field+"note")
        types[row["name"]] = row
    check.require(len(types) <= CATEGORIES, "weapon_types", f"at most {CATEGORIES}: the list picker offers them as categories")
    out["weapon_types"] = types

    tables = {}
    for row, field in check.named(data, "item_tables", width=40):
        die = check.number(row.get("die"), field+"die", 2)
        check.boolean(row.get("once"), field+"once")  # rolled once for the item (PG 80), or for each use (PG 89)
        expected = 1
        for i, line in enumerate(check.list(row.get("rows"), field+"rows")):
            path = f"{field}rows[{i}]."
            check.require(isinstance(line, dict), path[:-1], "expected an object")
            check.known(line, FIELDS["rows"], path[:-1])
            low = check.integer(line.get("min"), path+"min", 1)
            high = check.integer(line.get("max"), path+"max", low)
            check.require(low == expected, path+"min", "gap or overlap")
            expected = high + 1
            check.text(line.get("name"), path+"name", 60)
            check.text(line.get("effect"), path+"effect", 300)
        check.require(expected == die + 1, field+"rows", f"expected rows for every roll from 1 to {die}")
        tables[row["name"]] = row
    out["item_tables"] = tables

    ids = set()

    def entry_id(row, field):
        key = row.get("id")
        check.require(isinstance(key, str) and ID.fullmatch(key), field+"id",
                      "expected a lowercase id of letters, digits and hyphens, at most 24 characters")
        check.require(key not in ids, field+"id", f"duplicate id {key}")
        ids.add(key)
        return key

    def common(row, field):
        check.number(row.get("cost"), field+"cost", empty=True)
        check.choice(row.get("availability"), field+"availability", availability, empty=True)
        check.optional(row.get("note"), field+"note", 300)

    weapons = {}
    for row, field in check.named(data, "weapons", width=60):
        key = entry_id(row, field)
        check.choice(row.get("type"), field+"type", tuple(types))
        check.choice(row.get("skill"), field+"skill", tuple(skills))
        specs = dict.fromkeys(s["name"] for s in skills[row["skill"]]["specialisations"])
        check.choice(row.get("specialisation"), field+"specialisation", tuple(specs), empty=True)
        check.names(row.get("also"), field+"also", tuple(specs))  # other specialisations it is used with (p. 136)
        check.number(row.get("damage"), field+"damage", empty=True)
        check.names(row.get("bonus"), field+"bonus", tuple(stats))
        check.choice(row.get("range"), field+"range", ranges, empty=True)
        check.number(row.get("magazine"), field+"magazine", empty=True)
        check.number(row.get("encumbrance"), field+"encumbrance")
        check.number(row.get("magazine_cost"), field+"magazine_cost", empty=True)
        trait_list(row.get("traits"), field+"traits")
        check.choice(row.get("table"), field+"table", tuple(tables), empty=True)
        check.list(row.get("qualities"), field+"qualities", empty=True)
        for i, name in enumerate(row["qualities"]):
            check.choice(name, f"{field}qualities[{i}]", tuple(qualities))
        check.choice(row.get("reload"), field+"reload", ("magazine", "recharge"))
        check.choice(row.get("fires"), field+"fires",
                     tuple(dict.fromkeys(s["name"] for skill in skills.values() for s in skill["specialisations"])),
                     empty=True)
        common(row, field)
        weapons[key] = row
    out["weapons"] = weapons

    ammunition = {}
    for row, field in check.named(data, "ammunition", width=60):
        key = entry_id(row, field)
        check.signed(row.get("damage"), field+"damage")
        check.choice(row.get("range"), field+"range", ranges, empty=True)
        check.choice(row.get("magazine"), field+"magazine", ("half",), empty=True)
        trait_list(row.get("traits"), field+"traits")
        for i, item in enumerate(check.list(row.get("removes"), field+"removes", empty=True)):
            path = f"{field}removes[{i}]"
            check.require(isinstance(item, dict), path, "expected an object")
            check.known(item, FIELDS["removes"], path)
            trait_name(item.get("trait"), path+".trait", empty=False)
            check.names(item.get("weapons"), path+".weapons", tuple(weapons))
        check.names(row.get("types"), field+"types", tuple(types))
        check.names(row.get("excludes"), field+"excludes", tuple(weapons))
        trait_name(row.get("needs"), field+"needs")
        check.number(row.get("cost"), field+"cost", 1)
        check.choice(row.get("availability"), field+"availability", availability, empty=True)
        check.optional(row.get("note"), field+"note", 300)
        ammunition[key] = row
    out["ammunition"] = ammunition
    for row, field in check.named(data, "weapons", width=60):
        check.choice(row.get("ammunition"), field+"ammunition", tuple(ammunition), empty=True)

    modifications = {}
    for row, field in check.named(data, "modifications", width=60):
        key = entry_id(row, field)
        check.choice(row.get("kind"), field+"kind", KINDS)
        check.signed(row.get("sl"), field+"sl")
        check.number(row.get("range_steps"), field+"range_steps")
        check.number(row.get("magazine_multiplier"), field+"magazine_multiplier", 1)
        check.signed(row.get("encumbrance"), field+"encumbrance")
        trait_list(row.get("traits"), field+"traits")
        for i, name in enumerate(check.list(row.get("removes"), field+"removes", empty=True)):
            trait_name(name, f"{field}removes[{i}]", empty=False)
        for i, item in enumerate(check.list(row.get("raises"), field+"raises", empty=True)):
            path = f"{field}raises[{i}]"
            check.require(isinstance(item, dict), path, "expected an object")
            check.known(item, FIELDS["raises"], path)
            check.require(trait_name(item.get("trait"), path+".trait", empty=False).casefold() in traits
                          and traits[item["trait"].casefold()]["takes"] == "rating", path+".trait", "expected a rated trait")
            check.number(item.get("by"), path+".by", 1)
        check.optional(row.get("fits"), field+"fits")
        check.names(row.get("groups"), field+"groups", GROUPS, empty=False)
        check.names(row.get("types"), field+"types", tuple(types))
        for part in ("needs", "without"):
            for i, name in enumerate(check.list(row.get(part), field+part, empty=True)):
                trait_name(name, f"{field}{part}[{i}]", empty=False)
        check.boolean(row.get("discretion"), field+"discretion")
        common(row, field)
        modifications[key] = row
    out["modifications"] = modifications

    areas = {}
    for row, field in check.named(data, "armour_areas", width=32):
        check.names(row.get("locations"), field+"locations", tuple(locations), empty=False)
        areas[row["name"]] = row
    out["armour_areas"] = areas
    kinds = {}
    for row, field in check.named(data, "armour_types", width=32):
        check.boolean(row.get("powered"), field+"powered")
        check.optional(row.get("note"), field+"note")
        check.number(row.get("strength"), field+"strength")
        check.require(not row["strength"] or row["powered"], field+"strength", "only a powered type adds Strength")
        kinds[row["name"]] = row
    check.require(len(kinds) < CATEGORIES, "armour_types", f"at most {CATEGORIES - 1}: the list picker offers them, "
                  "and force fields, as categories")
    out["armour_types"] = kinds

    armour = {}
    for row, field in check.named(data, "armour", width=60):
        key = entry_id(row, field)
        check.choice(row.get("type"), field+"type", tuple(kinds))
        check.names(row.get("areas"), field+"areas", tuple(areas))
        check.require("armour" in row, field+"armour", "missing field")
        check.number(row["armour"], field+"armour", empty=True)
        check.require((row["armour"] is None) == (not row["areas"]), field+"armour",
                      "expected a number with areas, or null with none (a shield)")
        worn = check.number(row.get("worn"), field+"worn")
        carried = check.number(row.get("carried"), field+"carried", empty=True)
        check.require(carried is None or carried >= worn, field+"carried", "expected at least the worn value")
        trait_list(row.get("traits"), field+"traits")
        common(row, field)
        armour[key] = row
    out["armour"] = armour

    fields = {}
    for row, field in check.named(data, "force_fields", width=60):
        key = entry_id(row, field)
        check.require(isinstance(row.get("protection"), str) and DICE.fullmatch(row["protection"]),
                      field+"protection", "expected dice such as 1d10 or 1d10+5")
        check.number(row.get("overload"), field+"overload", 1)
        check.number(row.get("encumbrance"), field+"encumbrance")
        common(row, field)
        fields[key] = row
    out["force_fields"] = fields

    gear = {}
    for row, field in check.named(data, "gear", width=60):
        key = entry_id(row, field)
        check.text(row.get("category"), field+"category", 40)
        check.number(row.get("encumbrance"), field+"encumbrance")
        check.number(row.get("limit"), field+"limit")
        common(row, field)
        gear[key] = row
    check.require(len({row["category"] for row in gear.values()}) <= CATEGORIES, "gear",
                  f"at most {CATEGORIES} categories: the list picker offers them as categories")
    out["gear"] = gear

    weights = data.get("encumbrance")
    check.require(isinstance(weights, dict) and weights.keys() == {"over", "double"}, "encumbrance",
                  "expected an object with over and double")
    for name in ("over", "double"):
        check.choice(weights[name], "encumbrance."+name, tuple(conditions))
    out["encumbrance"] = dict(weights)
    roles = data.get("trait_roles")
    check.require(isinstance(roles, dict) and roles.keys() == ROLES.keys(), "trait_roles",
                  "expected an object with " + " and ".join(ROLES))
    for role, takes in ROLES.items():
        name = trait_name(roles[role], "trait_roles."+role, empty=False)
        check.require(traits[name.casefold()]["takes"] == takes, "trait_roles."+role, f"expected a trait that takes {takes}")
    out["trait_roles"] = {role: traits[name.casefold()]["name"] for role, name in roles.items()}
    out["gear_notes"] = check_object(data, "gear_notes", NOTES, check)
    return out


def check_object(data, key, names, check):
    value = data.get(key)
    check.require(isinstance(value, dict) and value.keys() == set(names), key, "expected an object with " + ", ".join(names))
    return {name: check.text(value[name], f"{key}.{name}", 200) for name in names}


def _listed(text):
    return [part.strip() for part in (text or "").split(",") if part.strip()]


def stored_problem(conn, data):
    """A list name saved on a sheet that this file no longer holds, as the fault to report, or ""."""
    armoury = data.armoury
    found = {"weapons": armoury["weapons"], "ammunition": {**armoury["ammunition"], **armoury["weapons"]},
             "weapon_types": armoury["weapon_types"], "armour_types": armoury["armour_types"],
             "armour": {**armoury["armour"], **armoury["force_fields"]}, "gear": armoury["gear"],
             "skills": data.skills, "qualities": armoury["qualities"], "modifications": armoury["modifications"],
             "armour_areas": armoury["armour_areas"], "characteristics": data.characteristics}
    for table, column, key, many in (
        ("im_weapons", "entry", "weapons", False), ("im_weapons", "ammunition", "ammunition", False),
        ("im_weapons", "type", "weapon_types", False), ("im_weapons", "skill", "skills", False),
        ("im_weapons", "qualities", "qualities", True), ("im_weapons", "modifications", "modifications", True),
        ("im_weapons", "bonus", "characteristics", True), ("im_armour", "entry", "armour", False),
        ("im_armour", "type", "armour_types", False), ("im_armour", "qualities", "qualities", True),
        ("im_armour", "areas", "armour_areas", True), ("im_gear", "entry", "gear", False),
    ):
        for value, in conn.execute(f"SELECT DISTINCT {column} FROM {table} WHERE {column}<>''"):
            for name in (_listed(value) if many else (value,)):
                if name not in found[key]:
                    return f"{key} lacks {name!r} used by {table}.{column}"
    known = {name.casefold(): row for name, row in armoury["traits"].items()}
    for table in ("im_weapons", "im_armour"):
        for value, in conn.execute(f"SELECT DISTINCT traits FROM {table} WHERE traits<>''"):
            for text in _listed(value):
                problem = trait_problem(text, known, data.conditions, armoury["ranges"])
                if problem:
                    return f"traits lack {text!r} used by {table}.traits ({problem})"
    for value, in conn.execute("SELECT DISTINCT range FROM im_weapons WHERE range<>''"):
        if value not in armoury["ranges"]:
            return f"ranges lack {value!r} used by im_weapons.range"
    for skill, name in conn.execute("SELECT DISTINCT skill, specialisation FROM im_weapons WHERE specialisation<>''"):
        if name not in {s["name"] for s in data.skills[skill]["specialisations"]}:
            return f"skills ({skill}).specialisations lack {name!r} used by im_weapons.specialisation"
    for value, in conn.execute("SELECT DISTINCT rend FROM im_armour WHERE rend<>''"):
        for part in value.split(";"):
            place = part.strip().rpartition(" ")[0]
            if place not in data.hit_locations:
                return f"hit_locations lack {place!r} used by im_armour.rend"
    return ""
