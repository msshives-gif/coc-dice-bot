"""Optional starting tables. Routes spend slots in prerequisite order, lowest tier first."""
from collections import Counter
from hashlib import sha256
import json

from engine.storage.content import entries, fields, integer, reference, require, text, unique


KEYS = {
    "root.creation": "stats saves health credits tiers prerequisites classes trinkets patches",
    **{"root.creation." + key: "dice sides add" for key in ("stats", "saves", "health")},
    "root.creation.credits": "dice sides kit cash",
    "root.creation.classes[]": "name adjust choice wounds fixed routes loadouts",
    "root.creation.classes[].loadouts[]": "face armour weapons note",
    "root.creation.classes[].loadouts[].armour": "name ap",
    "root.creation.classes[].loadouts[].weapons[]": "name loaded",
    "root.creation.trinkets[]": "face name",
    "root.creation.patches[]": "face name",
}


def _shape(row, pattern, path, optional=()):
    keys = KEYS["root.creation" + pattern].split()
    fields(row, keys, path, required=[k for k in keys if k not in optional], indexed=True)


def _kit(row, path, combat):
    _shape(row, ".classes[].loadouts[]", path)
    armour = row["armour"]
    if isinstance(armour, dict):
        _shape(armour, ".classes[].loadouts[].armour", path + ".armour")
        text(armour["name"], path + ".armour.name", 40, forbidden="@")
        integer(armour["ap"], path + ".armour.ap", 1, 9999)
        require(armour["name"] not in combat["armour"], path + ".armour", "use the installed profile")
    else:
        reference(armour, combat["armour"], path + ".armour", "unknown armour")
    if row["note"] != "":
        text(row["note"], path + ".note", 100, forbidden="@")
    for i, weapon in enumerate(entries(row["weapons"], path + ".weapons", 2, empty=True)):
        here = f"{path}.weapons[{i}]"
        _shape(weapon, ".classes[].loadouts[].weapons[]", here, ("loaded",))
        name = reference(weapon["name"], combat["weapons"], here + ".name", "unknown weapon")
        if "loaded" in weapon:
            capacity = combat["weapons"][name]["shots"]
            require(capacity, here + ".loaded", "weapon takes no ammunition")
            integer(weapon["loaded"], here + ".loaded", 0, capacity)


def allowed(data, code, known):
    needs = data["prerequisites"].get(code)
    return not needs or not known.isdisjoint(needs)


def can_complete(data, slots, known):
    if not slots:
        return True
    return any(code not in known
               and can_complete(data, slots[1:], known | {code}) for code in data["by_tier"][slots[0]])


def _skills(raw, skills):
    tiers = entries(raw["tiers"], "root.creation.tiers", 3)
    require(len(tiers) == 3 and all(isinstance(t, str) for t in tiers)
            and set(tiers) == {s["tier"] for s in skills.values()}, "root.creation.tiers", "list three tiers in order")
    by_tier = [[k for k, s in skills.items() if s["tier"] == t] for t in tiers]
    path = "root.creation.prerequisites"
    higher = by_tier[1] + by_tier[2]
    links = raw["prerequisites"]
    fields(links, higher, path, indexed=True)
    require(len(links) == len(higher), path, "missing higher-tier entry")
    for i, (code, choices) in enumerate(links.items()):
        here = f"{path}[{i}]"
        lower = by_tier[0] if code in by_tier[1] else by_tier[1]
        seen = set()
        for key in entries(choices, here):
            reference(key, lower, here, "expected the preceding tier")
            unique(seen, key, here, "duplicate prerequisite")
    return by_tier


def validate(raw, book):
    path = "root.creation"
    _shape(raw, "", path)
    require(book.combat, path, "requires combat profiles")
    data = dict(raw, by_tier=_skills(raw, book.skills), classes={})
    for key in ("stats", "saves", "health", "credits"):
        pool, here = raw[key], path + "." + key
        _shape(pool, "." + key, here)
        integer(pool["dice"], here + ".dice", 1, 5)
        integer(pool["sides"], here + ".sides", 2, 100)
        for field in (("kit", "cash") if key == "credits" else ("add",)):
            integer(pool[field], here + "." + field, 1 if key == "credits" else 0, 9999)
    for key in ("trinkets", "patches"):
        rows = entries(raw[key], path + "." + key, 100)
        require(len(rows) == 100, path + "." + key, "one row per percentile")
        for i, row in enumerate(rows):
            here = f"{path}.{key}[{i}]"
            _shape(row, "." + key + "[]", here)
            integer(row["face"], here + ".face", i, i)
            text(row["name"], here + ".name", 65, forbidden="@")
    for i, row in enumerate(entries(raw["classes"], path + ".classes")):
        here = f"{path}.classes[{i}]"
        _shape(row, ".classes[]", here)
        name = reference(row["name"], book.classes, here + ".name", "unknown class")
        require(name not in data["classes"] and "response" in book.classes[name], here, "duplicate or missing response")
        fields(row["adjust"], book.scores, here + ".adjust", indexed=True)
        for code, amount in row["adjust"].items():
            integer(amount, here + ".adjust." + code, -999, 999)
        integer(row["choice"], here + ".choice", -999, 999)
        integer(row["wounds"], here + ".wounds", 1, 999)
        fixed = set()
        for code in entries(row["fixed"], here + ".fixed", 5, empty=True):
            reference(code, book.skills, here + ".fixed", "unknown skill")
            unique(fixed, code, here + ".fixed")
        require(all(allowed(data, code, fixed) for code in fixed), here + ".fixed", "missing prerequisite")
        for j, route in enumerate(entries(row["routes"], here + ".routes", 5)):
            place = f"{here}.routes[{j}]"
            for tier in entries(route, place, 5):
                integer(tier, place, 0, 2)
            require(Counter(route) not in map(Counter, row["routes"][:j]), place, "duplicate skill route counts")
            require(can_complete(data, route, fixed), place, "impossible skill route")
        kits = entries(row["loadouts"], here + ".loadouts", 10)
        require(len(kits) == 10, here + ".loadouts", "one row per face")
        for face, kit in enumerate(kits):
            where = f"{here}.loadouts[{face}]"
            _kit(kit, where, book.combat)
            integer(kit["face"], where + ".face", face, face)
        data["classes"][name] = row
    require(data["classes"].keys() == book.classes.keys(), path + ".classes", "missing class")
    # A restart must never reinterpret a stored face or a choice with different rules.
    terms = (raw, book.stats, book.saves, book.classes, book.skills, book.rules["minimum"],
             book.combat["armour"], book.combat["weapons"])
    data["version"] = sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
    return data
