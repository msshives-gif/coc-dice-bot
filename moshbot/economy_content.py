"""Optional ship accounts, outfitting and rescue tables (SBT 2, 28–30, 33, 40–41)."""
from moshbot.battle_content import OUTPUT

from engine.storage.content import entries, fields, integer, member, reference, require, text, unique

MAX = 999_999_999_999
EMPLOYERS = ("company", "military", "owner_operator", "freelancer")
EXPENSES = "refuel cores repairs upgrades weapons"
EFFECTS = {
    "score": "field amount", "max_fuel": "amount", "max_hull": "value", "upgrade_slots": "amount",
    "hardpoint": "factor", "output_step": "steps", "jump": "rating", "class_step": "",
    "capacity": "field per", "rest_sign": "", "ignore_hit": "",
}
SCHEMA = {
    "": "prices payers fittings bankruptcy distress rest_model",
    ".rest_model": "name extra",
    ".prices": "fuel core",
    ".prices.fuel": " ".join(map(str, range(1, 10))),
    ".payers": " ".join(EMPLOYERS),
    **{".payers." + k: EXPENSES for k in EMPLOYERS},
    ".fittings[]": "name kind price time port bonus resupply effect topic reminder aliases defensive",
    ".fittings[].effect": "code field amount value factor steps rating per",
    ".bankruptcy": "start success critical failure",
    ".bankruptcy.start": "dice sides add",
    ".bankruptcy.failure": "dice sides multiplier",
    ".bankruptcy.success[]": "name code kind count dice sides multiplier",
    ".bankruptcy.critical[]": "name code kind count dice sides multiplier",
    ".distress": "die rows",
    ".distress.rows[]": "low high name dice sides unit save sign loss",
    ".distress.rows[].loss": "dice sides",
}
KEYS = {"root.ships.economy" + k: v for k, v in SCHEMA.items()}


def check(row, path, keys, optional=""):
    needed = keys.split()
    fields(row, needed + optional.split(), path, required=needed, indexed=True)


def pool(row, path):
    return integer(row["dice"], path, 1, 10) * integer(row["sides"], path, 2, 100)


def credit(value, path):
    return integer(value, path, 0, MAX)


def effect(row, path):
    fields(row, SCHEMA[".fittings[].effect"].split(), path, required=("code",), indexed=True)
    code = reference(row["code"], EFFECTS, path, "unknown fitting effect")
    check(row, path, "code " + EFFECTS[code])
    if code in ("capacity", "score"):
        allowed = ("crew_capacity", "cryopods") if code == "capacity" else ("thrusters", "systems")
        require(member(row["field"], allowed), path, "unknown field")
    for key, high in (("amount", 9999 if code == "max_fuel" else 99), ("value", 9), ("factor", 99),
                      ("rating", 9), ("per", 9999)):
        if key in row:
            integer(row[key], path, 1, high)
    if code == "output_step":
        seen = set()
        for pair in entries(row["steps"], path, 12):
            require(isinstance(pair, list) and len(pair) == 2 and all(
                isinstance(v, str) and OUTPUT.fullmatch(v) for v in pair), path, "expected output pair")
            unique(seen, pair[0], path, "duplicate output")


def fittings(rows, path):
    names = set()
    for i, row in enumerate(entries(rows, path, 100)):
        key = f"{path}[{i}]"
        check(row, key, "name kind price time port", "effect bonus resupply topic reminder aliases defensive")
        for name in (row["name"], *entries(row.get("aliases", []), key, 10, empty=True)):
            unique(names, text(name, key, 40, forbidden="@"), key, "duplicate fitting")
        for field in ("time", "port"):
            text(row[field], key, 40, forbidden="@")
        if row["price"] is not None:
            credit(row["price"], key)
        require(member(row["kind"], ("weapon", "minor", "major")), key, "unknown fitting kind")
        if row["kind"] == "weapon":
            integer(row.get("bonus"), key, 0, 99)
            credit(row.get("resupply", 0), key)
            require(type(row.get("defensive", False)) is bool and "effect" not in row, key, "weapon fields")
        else:
            require(not {"bonus", "resupply", "defensive"}.intersection(row), key, "weapon fields on upgrade")
            if "effect" in row:
                effect(row["effect"], key)
        if "reminder" in row or "topic" in row:
            text(row.get("reminder"), key, 120, forbidden="@")
            require(member(row.get("topic"), ("battle", "movement", "travel", "repair", "rest", "none")),
                    key, "unknown reminder topic")


def bankruptcy(data, path):
    check(data, path, SCHEMA[".bankruptcy"])
    for key, extra in (("start", "add"), ("failure", "multiplier")):
        row = data[key]
        check(row, path, "dice sides " + extra)
        maximum = pool(row, path)
        if key == "start":
            integer(row["add"], path, 0, 99 - maximum)
        else:
            integer(row[extra], path, 1, MAX // maximum)
    for result in ("success", "critical"):
        names, seen = set(), set()
        for row in entries(data[result], path, 4):
            check(row, path, "code name", "kind count dice sides multiplier")
            unique(names, text(row["name"], path, 40, forbidden="@"), path, "duplicate outcome")
            code = row["code"]
            require(member(code, ("repair", "upgrade", "pay", "salary", "raise")), path, "unknown outcome")
            seen.add(code)
            required = "code name"
            if code in ("upgrade", "repair"):
                require(member(row.get("kind"), ("major", "minor")), path, "missing repair or upgrade kind")
                required += " kind"
            if code == "repair" and "count" in row:
                integer(row["count"], path, 1, 99)
                required += " count"
            elif code != "upgrade":
                required += " dice sides"
            if code == "pay":
                required += " multiplier"
            check(row, path, required)
            if "dice" in row:
                maximum = pool(row, path)
                if code == "pay":
                    integer(row["multiplier"], path, 1, MAX // maximum)
        require(len(seen) == 4 and seen >= {"repair", "upgrade", "raise"}, path, "four distinct outcomes")


def distress(data, path, book):
    check(data, path, SCHEMA[".distress"])
    die = integer(data["die"], path, 2, 100)
    face = 0
    for row in entries(data["rows"], path, die):
        check(row, path, "low high name", "dice sides unit save sign loss")
        integer(row["low"], path, face, face)
        face = integer(row["high"], path, face, die - 1) + 1
        text(row["name"], path, 60, forbidden="@")
        if {"dice", "sides", "unit"}.intersection(row):
            check(row, path, "low high name dice sides unit", "save sign loss")
            pool(row, path)
            text(row["unit"], path, 20, forbidden="@")
        if {"save", "sign", "loss"}.intersection(row):
            reference(row.get("save"), book.saves, path, "unknown Save")
            require(row.get("sign", "minus") == "minus", path, "unknown sign")
            if "loss" in row:
                check(row["loss"], path, "dice sides")
                pool(row["loss"], path)
    require(face == die, path, "incomplete distress table")


def validate(data, book):
    path = "ships.economy"
    check(data, path, "prices payers fittings bankruptcy distress", "rest_model")
    if "rest_model" in data:
        model = data["rest_model"]
        check(model, path, "name extra")
        text(model["name"], path, 32, forbidden="@")
        integer(model["extra"], path, 1, 99)
    prices = data["prices"]
    check(prices, path, "fuel core")
    credit(prices["core"], path)
    check(prices["fuel"], path, "", SCHEMA[".prices.fuel"])
    for value in prices["fuel"].values():
        credit(value, path)
    check(data["payers"], path, SCHEMA[".payers"])
    for expenses in data["payers"].values():
        check(expenses, path, EXPENSES)
        for cell in expenses.values():
            require(member(cell, ("covered", "approved", "crew")), path, "unknown payer")
    fittings(data["fittings"], path + ".fittings")
    bankruptcy(data["bankruptcy"], path + ".bankruptcy")
    distress(data["distress"], path + ".distress", book)
