"""Private combat profiles, also used to validate typed weapons before saving them."""
import re

from engine.storage.content import boolean, entries, fields, integer, reference, require, text, unique

DICE = re.compile(r"([1-9]|10)d([2-9]|[1-9][0-9]|100)(?:\+([0-9]{1,3}))?")
WEAPON = "name range damage shots wound"
OPTIONS = "special manual aa minus plus far far_damage"
KEYS = {
    "root.combat": "stat strength ranges weapons armour cover wounds",
    "root.combat.weapons[]": WEAPON + " " + OPTIONS,
    "root.combat.armour[]": "name ap dr special",
    "root.combat.cover[]": "name ap dr special",
    "root.combat.wounds[]": "code name rows",
    "root.combat.wounds[].rows[]": "face note bleeding loss dice minimum stress fatal",
}


def label(value, path, limit=40):
    return text(value, path, limit, forbidden="@")


def wound_codes(expression):
    return re.split(r"[|&]", expression)


def weapon(row, path, data):
    fields(row, (WEAPON + " " + OPTIONS).split(), path, required=WEAPON.split(), indexed=True)
    label(row["name"], path + ".name")
    if "special" in row:
        label(row["special"], path + ".special", 160)
    for key in ("range", "minus", "plus", "far"):
        if key in row:
            reference(row[key], data["ranges"], path + "." + key, "unknown range")
    require(("far" in row) == ("far_damage" in row), path, "supply both far and far_damage")
    for key in ("damage", "far_damage"):
        if key in row:
            expr = label(row[key], path + "." + key)
            require(DICE.fullmatch(expr) or re.fullmatch("[0-9]{1,3}", expr) or expr == "stat/10",
                    path + "." + key, "expected dice, fixed damage or stat/10")
    for key in ("manual", "aa"):
        if key in row:
            boolean(row[key], path + "." + key)
    if row["shots"] is not None:
        integer(row["shots"], path + ".shots", 1, 9999)
    elif row.get("manual"):
        raise ValueError(path + ".manual requires a magazine")
    expr = label(row["wound"], path + ".wound", 64)
    parts = wound_codes(expr)
    require(len(parts) <= 2, path + ".wound", "use one or two columns")
    require("&" not in expr or (len(set(parts)) == 2 and all(code in data["wounds"] for code in parts)),
            path + ".wound", "dual wounds need two distinct unsigned columns")
    for code in parts:
        reference(code[:-1] if code.endswith(("+", "-")) else code,
                  data["wounds"], path + ".wound", "unknown Wound code")


def validate(raw, stats, scores):
    base = "root.combat"
    members = KEYS[base].split()
    fields(raw, members, base, required=members, indexed=True)
    for key in ("stat", "strength"):
        reference(raw[key], stats, base + "." + key, "unknown Stat")
    data = dict(raw)
    seen = set()
    for i, name in enumerate(entries(raw["ranges"], base + ".ranges", 25)):
        path = f"{base}.ranges[{i}]"
        unique(seen, label(name, path, 24), path, "duplicate range")
    for group in ("wounds", "armour", "cover", "weapons"):
        index = data[group] = {}
        names = set()
        for i, row in enumerate(entries(raw[group], base + "." + group, {"wounds": 10, "cover": 25}.get(group))):
            path = f"{base}.{group}[{i}]"
            if group == "weapons":
                weapon(row, path, data)
            elif group == "wounds":
                fields(row, ("name", "code", "rows"), path, required=("name", "code", "rows"), indexed=True)
                code = label(row["code"], path + ".code", 20)
                require(re.fullmatch("[a-z][a-z_0-9]*", code) and code not in index, path + ".code",
                        "expected a unique lowercase identifier")
                rows = entries(row["rows"], path + ".rows", 10)
                require(len(rows) == 10, path + ".rows", "one row per die face")
                for face, item in enumerate(rows):
                    here = f"{path}.rows[{face}]"
                    fields(item, KEYS[base + ".wounds[].rows[]"].split(), here, required=("face", "note"), indexed=True)
                    integer(item["face"], here + ".face", face, face)
                    label(item["note"], here + ".note", 160)
                    for k in ("bleeding", "minimum", "stress", "dice"):
                        if k in item:
                            integer(item[k], here + "." + k, 2 if k == "stress" else 1, 10 if k == "dice" else 100)
                    require(("loss" in item) == ("dice" in item), here, "loss needs a dice count")
                    if "loss" in item:
                        reference(item["loss"], scores, here + ".loss", "unknown score")
                    if "fatal" in item:
                        boolean(item["fatal"], here + ".fatal")
            else:
                fields(row, ("name", "ap", "dr", "special"), path, required=("name", "ap", "dr"), indexed=True)
                integer(row["ap"], path + ".ap", 1, 9999)
                integer(row["dr"], path + ".dr", 0, 9999)
                if "special" in row:
                    label(row["special"], path + ".special", 160)
            name = label(row["name"], path + ".name")
            unique(names, name, path + ".name", "duplicate name")
            index[row.get("code", name)] = row
    return data
