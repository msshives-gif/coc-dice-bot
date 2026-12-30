"""Installed manifests and tracker (SBT 4–7, 10–26, 31, 35)."""
from moshbot import battle_content, economy_content, upkeep_content
from engine.storage.content import entries, fields, integer, member, reference, require, text, unique

CODES = ("fuel_leak", "weapons_offline", "navigation_offline", "hull_breach", "life_support", "destroyed")
LIMITS = dict(jump=9, hull=9, thrusters=99, battle=99, battle_base=99, systems=99,
              crew=99999, cryopods=9999, escape_pods=9999, fuel=9999, hardpoints=99,
              upgrades=99, cost=999999999999, page=999)
LIMITS["class"] = 9
KEYS = {
    **upkeep_content.KEYS, **battle_content.KEYS, **economy_content.KEYS,
    "root.ships": "list megadamage rules upkeep battle economy",
    "root.ships.list[]": "name make model weapons installed output needs_weapon note " + " ".join(LIMITS),
    "root.ships.list[].weapons[]": "name bonus",
    "root.ships.list[].output": "dice sides",
    "root.ships.megadamage[]": "total name effect code dice chance smoke",
    "root.ships.megadamage[].dice": "dice sides unit",
    "root.ships.rules": "crew_stress jump breach_save explosion",
    "root.ships.rules.jump": "dice sides",
}


def shape(row, key, optional=()):
    keys = KEYS["root.ships" + key].split()
    path = "ships" + key
    fields(row, keys, path, required=[k for k in keys if k not in optional], indexed=True)
    return path


def pool(item, key):
    path = shape(item, key)
    integer(item["dice"], path + ".dice", 1, 10)
    integer(item["sides"], path + ".sides", 2, 100)


def validate(raw, book):
    shape(raw, "", ("upkeep", "battle", "economy"))
    if "economy" in raw:
        economy_content.validate(raw["economy"], book)
    if "battle" in raw:
        battle_content.validate(raw["battle"])
    if "upkeep" in raw:
        upkeep_content.validate(raw["upkeep"], book)
    names = set()
    for i, row in enumerate(entries(raw["list"], "ships.list", 30)):
        shape(row, ".list[]")
        path = f"ships.list[{i}]."
        for k in ("name", "make", "model", "note"):
            if k != "note" or row[k] != "":
                text(row[k], path + k, 100 if k == "note" else 32, forbidden="@")
        unique(names, row["name"], path + "name")
        for k, cap in LIMITS.items():
            integer(row[k], path + k, int(k in ("crew", "page")), cap)
        require(row["battle_base"] <= row["battle"], path + "battle_base", "exceeds Battle")
        require(type(row["needs_weapon"]) is bool, path + "needs_weapon", "expected boolean")
        if isinstance(row["output"], dict):
            pool(row["output"], ".list[].output")
        else:
            integer(row["output"], path + "output", 0, 999)
        for k, maximum in (("weapons", "hardpoints"), ("installed", "upgrades")):
            items = entries(row[k], path + k, empty=True)
            require(len(items) <= row[maximum], path + k, "too many installed")
            for item in items:
                if k == "weapons":
                    shape(item, ".list[].weapons[]")
                    integer(item["bonus"], path + k, 0, 99)
                    item = item["name"]
                text(item, path + k, 60, forbidden="@")
        require(row["battle"] >= row["battle_base"] + sum(w["bonus"] for w in row["weapons"]),
                path + "battle", "missing installed weapon bonuses")
    if benefit := raw.get("economy", {}).get("rest_model"):
        require(any(r["name"] == benefit["name"] for r in raw["list"]), "ships.economy.rest_model", "unknown model")
    rows = entries(raw["megadamage"], "ships.megadamage", 100)
    codes = set()
    require(len(rows) > 1, "ships.megadamage", "missing destruction threshold")
    for i, row in enumerate(rows):
        path = shape(row, ".megadamage[]", ("code", "dice", "chance", "smoke"))
        integer(row["total"], path + ".total", i, i)
        text(row["name"], path + ".name", 40, forbidden="@")
        text(row["effect"], path + ".effect", 120, forbidden="@")
        if "smoke" in row:
            hazards = (book.care or {}).get("hazards", {})
            key = reference(row["smoke"], hazards, path + ".smoke", "unknown hazard")
            require(hazards[key]["effect"] == "toxic", path + ".smoke", "expected a toxic hazard")
        if "code" in row:
            code = row["code"]
            require(member(code, CODES) and code not in codes, path, "unknown or repeated code")
            codes.add(code)
        require((row.get("code") == "destroyed") == (i == len(rows)-1), path, "destroyed must end tracker")
        if row.get("code") == "navigation_offline":
            require("chance" in row, path + ".chance", "missing data loss chance")
        if row.get("code") == "destroyed":
            require("dice" in row, path + ".dice", "missing evacuation interval")
        if "dice" in row:
            pool(row["dice"], ".megadamage[].dice")
            unit = text(row["dice"]["unit"], path + ".unit", 20)
            require(unit.isalpha(), path, "expected a unit word")
        if "chance" in row:
            integer(row["chance"], path + ".chance", 1, 100)
    require(codes == set(CODES), "ships.megadamage", "missing required effect code")
    rules = raw["rules"]
    shape(rules, ".rules", ("explosion",))
    reference(rules["breach_save"], book.saves, "ships.rules.breach_save", "unknown Save")
    if "explosion" in rules:
        text(rules["explosion"], "ships.rules.explosion", 30, forbidden="@")
    if book.combat:
        require(rules.get("explosion", "fire") in book.combat["wounds"], "ships.rules.explosion",
                "unknown Wound column")
    integer(rules["crew_stress"], "ships.rules.crew_stress", 1, 100)
    pool(rules["jump"], ".rules.jump")
    return raw
