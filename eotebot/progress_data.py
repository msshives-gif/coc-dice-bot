"""Optional prices, carrying rules and combat choices. Positions never identify a rule."""
import re

from engine.storage import content as c
from eotebot.dice import digest

PRICES = "skill extra characteristic skill_cap characteristic_cap specialisation outside talents".split()
LOAD = "base stat affected reduction".split()
ITEM = "key label kind encumbrance price increase".split()
ARMOUR = ("soak", "defence")
DETAILS = ("page", "restricted", "rarity", "hp")
EXTRA = (*ARMOUR, *DETAILS, "notice")
CHOICE = "key label side cost special repeat role condition".split()
ROLES = ("recover_strain", "suffer_strain", "critical", "quality", "reminder", "story")
CONDITIONS = ("any", "attack", "target", "ranged", "close", "hit", "damage", "manual")
TIERS = tuple(map(str, range(1, 6)))
MEMBERS = ("advancement", "gear", "spending")


def known(where, key):
    return key in {"root.advancement": PRICES, "root.advancement.talents": TIERS,
                   "root.gear": (*LOAD, "items"), "root.gear.items": (*ITEM, *EXTRA),
                   "root.spending": CHOICE}.get(where.split("[")[0], ())


def advancement(row):
    path = "root.advancement"
    c.fields(row, PRICES, path, required=PRICES, indexed=True)
    for k in PRICES[:-1]:
        c.integer(row[k], path + "." + k, 1, 5 if k.endswith("_cap") else 9999)
    c.fields(row["talents"], TIERS, path + ".talents", required=TIERS, indexed=True)
    for tier in TIERS:
        c.integer(row["talents"][tier], path + ".talents." + tier, 1, 9999)
    return dict(row, digest=digest(row))


def named(rows, path, fields, extra=()):
    names = set()
    for i, row in enumerate(c.entries(rows, path, empty=bool(extra))):
        at = f"{path}[{i}]"
        c.fields(row, (*fields, *extra), at, required=fields, indexed=True)
        code = row["key"]
        c.require(isinstance(code, str) and re.fullmatch("[a-z][a-z0-9_]{0,29}", code),
                  at + ".key", "expected a lowercase identifier")
        c.text(row["label"], at + ".label", 55, forbidden="@*`|<>")
        c.unique(names, code, at + ".key", "duplicate key or label")
        if code != row["label"].casefold():
            c.unique(names, row["label"], at + ".label", "duplicate key or label")
        yield at, code, row


def details(item, at):
    for field in ("page", "rarity", "hp"):
        if field in item:
            c.integer(item[field], at + "." + field, int(field == "page"), 999999999)
    c.boolean(item.get("restricted", False), at + ".restricted")


def gear(row, stats):
    path = "root.gear"
    c.fields(row, (*LOAD, "items"), path, required=LOAD, indexed=True)
    for field in ("base", "reduction"):
        c.integer(row[field], path + "." + field, 1, 999)
    c.reference(row["stat"], stats, path + ".stat", "unknown characteristic")
    keys = c.entries(row["affected"], path + ".affected", 2)
    for key in keys:
        c.reference(key, stats, path + ".affected", "unknown characteristic")
    c.require(len(set(keys)) == 2 and row["stat"] in keys, path + ".affected", "expected two including stat")
    items = {}
    for at, code, item in named(row.get("items", []), path + ".items", ITEM, EXTRA):
        kind = c.reference(item["kind"], ("item", "armour"), at + ".kind", "expected item or armour")
        fields = ITEM + (list(ARMOUR) if kind == "armour" else [])
        c.fields(item, (*fields, *DETAILS, "notice"), at, required=fields, indexed=True)
        details(item, at)
        if "notice" in item:
            c.require(item["notice"] in (("shield", "environment", "plating", "sealed") if kind == "armour"
                                          else ("cyber",)),
                      at + ".notice", "unknown item notice")
        for field in fields[3:]:
            c.integer(item[field], at + "." + field, 0, 999999999)
        items[code] = item
    return dict(row, items=items, digest=digest([row, stats]))


def spending(rows):
    choices = {}
    for at, code, row in named(rows, "root.spending", CHOICE):
        side = c.reference(row["side"], ("good", "bad"), at + ".side", "expected good or bad")
        role = c.reference(row["role"], ROLES, at + ".role", "unknown spending role")
        c.require(role in ("reminder", "story") or (role == "suffer_strain") == (side == "bad"),
                  at + ".role", "role on wrong side")
        condition = c.reference(row["condition"], CONDITIONS, at + ".condition", "unknown spending condition")
        required = {"recover_strain": "any", "suffer_strain": "any", "critical": "damage", "quality": "attack"}
        c.require(role not in required or condition == required[role], at + ".condition", "wrong condition for role")
        cost = c.integer(row["cost"], at + ".cost", 0, 99)
        special = c.integer(row["special"], at + ".special", 0, 2)
        c.require(cost or special, at, "expected a cost")
        repeat = c.boolean(row["repeat"], at + ".repeat")
        c.require(repeat == role.endswith("_strain"), at + ".repeat", "only strain repeats")
        choices[code] = row
    return choices
