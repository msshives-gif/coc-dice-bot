"""Optional maintenance tables (SBT 38–39)."""
from engine.storage.content import entries, fields, integer, reference, require, text

ROOT = "root.ships.upkeep"
PURPOSES = ("maintenance", "after_battle")
SCORES = ("thrusters", "battle", "systems", "max_hull", "upgrade_slots")
REMINDERS = ("low_air", "cryo_delay")
PARAMETERS = dict(low_air="", cryo_delay="", maintenance_sign="", all_rolls_sign="", fuel_leak="", capacity_half="",
                  fragile="amount", minimum_stress="amount", hazard="hazard", core_failure="chance",
                  jump_delay="chance dice sides unit", score="field")
KEYS = {
    ROOT: "issues repairs",
    ROOT + ".issues": "die rows",
    ROOT + ".issues.rows[]": "low high kind name effect effects reminder",
    ROOT + ".issues.rows[].effects[]": "code field amount dice sides chance unit hazard",
    ROOT + ".repairs": "start minor_days major_cost maintenance after_battle",
    ROOT + ".repairs.start": "dice sides add",
    ROOT + ".repairs.minor_days": "dice sides",
    ROOT + ".repairs.major_cost": "dice sides",
    **{ROOT + ".repairs." + k: "failure critical" for k in PURPOSES},
}


def shape(item, key, optional=()):
    path = ROOT + key
    keys = KEYS[path].split()
    fields(item, keys, path, required=[k for k in keys if k not in optional], indexed=True)
    return path


def pool(item, path):
    integer(item["dice"], path + ".dice", 1, 10)
    integer(item["sides"], path + ".sides", 2, 100)


def effect(item, path, book):
    fields(item, KEYS[ROOT + ".issues.rows[].effects[]"].split(), path, required=("code",), indexed=True)
    code = reference(item["code"], PARAMETERS, path + ".code", "unknown issue effect")
    keys = PARAMETERS[code].split()
    if code == "score":
        keys.extend(["amount"] if "amount" in item else ["dice", "sides"])
    fields(item, ("code", *keys), path, required=keys, indexed=True)
    if "amount" in keys:
        integer(item["amount"], path + ".amount", 1, 100)
    if "dice" in keys:
        pool(item, path)
    if "chance" in keys:
        integer(item["chance"], path + ".chance", 1, 100)
    if code == "jump_delay":
        require(text(item["unit"], path + ".unit", 16).isalpha(), path, "expected a time unit")
    if code == "score":
        reference(item["field"], SCORES, path + ".field", "unknown score")
    if code == "hazard":
        reference(item["hazard"], (book.care or {}).get("hazards", {}), path + ".hazard", "unknown hazard")


def validate(raw, book):
    shape(raw, "")
    table = raw["issues"]
    path = shape(table, ".issues")
    die = integer(table["die"], path + ".die", 2, 100)
    faces = set()
    for i, row in enumerate(entries(table["rows"], path + ".rows", die)):
        shape(row, ".issues.rows[]", ("effect", "effects", "reminder"))
        at = f"{path}.rows[{i}]"
        low = integer(row["low"], at + ".low", 0, die - 1)
        high = integer(row["high"], at + ".high", low, die - 1)
        span = range(low, high + 1)
        require(faces.isdisjoint(span), at, "overlapping faces")
        faces.update(span)
        reference(row["kind"], ("minor", "major"), at + ".kind", "unknown repair kind")
        text(row["name"], at + ".name", 48, forbidden="@")
        if "reminder" in row:
            reference(row["reminder"], ("air_supply", "travel"), at + ".reminder", "unknown reminder")
            if row["reminder"] == "travel":
                require(bool(row.get("effect")), at, "travel reminder needs effect text")
        if "effect" in row:
            text(row["effect"], at + ".effect", 120, forbidden="@")
        for j, change in enumerate(entries(row.get("effects", []), at + ".effects", 4, empty=True)):
            effect(change, f"{at}.effects[{j}]", book)
            if change["code"] in REMINDERS:
                require(bool(row.get("effect")), at, "reminder needs effect text")
    require(len(faces) == die, path, "incomplete table")
    rules = raw["repairs"]
    shape(rules, ".repairs")
    for key, item in rules.items():
        at = shape(item, ".repairs." + key)
        if key in PURPOSES:
            for name in item:
                integer(item[name], at + "." + name, 1, 4)
        else:
            pool(item, at)
            if key == "start":
                integer(item["add"], at + ".add", 0, 10)
                require(item["dice"] * item["sides"] + item["add"] <= 20, at, "at most 20 starting issues")
