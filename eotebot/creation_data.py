"""Private starting tables. Report positions, including for dynamic score keys."""
import re

from engine.storage import content as c
from eotebot.dice import digest
from eotebot.progress_data import named


FIELDS = {
    "creation": "picks credits species obligation motivation",
    "picks": "career specialisation",
    "credits": "start pocket",
    "pocket": "dice sides",
    "species": "key label page scores wound strain xp skills talents",
    "skills": "from count",
    "options": "key label xp",
    "obligation": "types twice party extras",
    "types": "key label low high",
    "twice": "low high",
    "party": "players value",
    "extras": "key label bonus amount cost",
    "motivation": "categories both",
    "categories": "key label low high table",
    "table": "key label low high",
    "both": "low high",
}


def known(where, key):
    group = where.rsplit(".", 1)[-1].split("[")[0]
    if group == "scores":
        return True  # Dynamic names are hidden by read_json and checked against the installation below.
    return key in FIELDS.get(group, "").split() or group == "species" and key in ("picks", "options")


def object_at(row, group, path):
    names = FIELDS[group].split()
    c.fields(row, names, path, required=names, indexed=True)


def rows(parent, group, path, minimum=1, maximum=None):
    values = parent[group]
    at = path + "." + group
    c.require(len(c.entries(values, at, maximum)) >= minimum, at, "too few entries")
    extra = ("options", "picks") if group == "species" else ()
    for where, key, row in named(values, at, FIELDS[group].split(), extra):
        derived = re.sub("[^a-z0-9]+", "_", row["label"].lower()).strip("_")[:30]
        c.require(key == derived, where + ".key", "key does not match label")
        yield where, row


def picks(row, path):
    object_at(row, "picks", path)
    for key, cap in (("career", 8), ("specialisation", 4)):
        c.integer(row[key], path + "." + key, 1, cap)


def species(data, path, book):
    # Outside grants must fit even the first tree with the least overlap (pp. 35, 48).
    careers = book.trees["careers"]
    outside_room = min(len(book.skills.keys() - set(careers[tree["career"]]["skills"]) - set(tree["skills"]))
                       for tree in book.trees["specialisations"].values())
    for at, row in rows(data, "species", path):
        for key, low, high in (("page", 1, 999), ("wound", 1, 30), ("strain", 1, 30), ("xp", 0, 999)):
            c.integer(row[key], at + "." + key, low, high)
        scores = row["scores"]
        c.fields(scores, book.characteristics, at + ".scores", indexed=True)
        c.require(scores.keys() == book.characteristics.keys(), at + ".scores", "missing characteristic")
        for i, score in enumerate(scores.values()):
            c.integer(score, f"{at}.scores[{i}]", 1, book.advancement["characteristic_cap"])
        seen = set()
        outside = False
        for i, grant in enumerate(c.entries(row["skills"], at + ".skills", empty=True)):
            where = f"{at}.skills[{i}]"
            object_at(grant, "skills", where)
            keys = c.entries(grant["from"], where + ".from", empty=True)
            c.integer(grant["count"], where + ".count", 1, len(keys) or len(book.skills))
            if not keys:
                c.require(not outside, where + ".from", "repeated outside grant")
                c.require(grant["count"] <= outside_room, where + ".count", "not enough outside skills")
                outside = True
            for j, code in enumerate(keys):
                field = f"{where}.from[{j}]"
                c.reference(code, book.skills, field, "unknown skill")
                c.unique(seen, code, field, "repeated skill")
        for i, code in enumerate(c.entries(row["talents"], at + ".talents", empty=True)):
            c.reference(code, book.trees["talents"], f"{at}.talents[{i}]", "unknown talent")
        if "picks" in row:
            picks(row["picks"], at + ".picks")
        if "options" in row and row["options"] != []:
            for where, option in rows(row, "options", at, 2, 5):
                c.integer(option["xp"], where + ".xp", 0, 999)


def bands(parent, path, group, special=None):
    sides = 10 if group == "categories" else 100
    seen = set()
    items = list(rows(parent, group, path, 1 if sides == 10 else 2, 6 if sides == 10 else sides))
    if special:
        object_at(parent[special], special, path + "." + special)
        items.append((path + "." + special, parent[special]))
    for where, row in items:
        low = c.integer(row["low"], where + ".low", 1, sides)
        high = c.integer(row["high"], where + ".high", 1, sides)
        c.require(high >= low, where + ".high", "reversed range")
        values = range(low, high + 1)
        c.require(seen.isdisjoint(values), where, "overlapping ranges")
        seen.update(values)
        if group == "categories" and "table" in row:
            bands(row, where, "table")
    c.require(len(seen) == sides, path + "." + group, "incomplete ranges")


def dependencies(data):
    # Report the guided dependency before checking the tree table's own price dependency.
    c.require("trees" in data and "advancement" in data, "root.creation",
              "guided creation needs the trees and advancement tables")


def validate(data, book):
    path = "root.creation"
    names = FIELDS["creation"].split()
    c.fields(data, names, path, required=names[1:], indexed=True)
    if "picks" in data:
        picks(data["picks"], path + ".picks")
    credits = data["credits"]
    object_at(credits, "credits", path + ".credits")
    c.integer(credits["start"], path + ".credits.start", 0, 999999)
    pocket = credits["pocket"]
    object_at(pocket, "pocket", path + ".credits.pocket")
    c.integer(pocket["dice"], path + ".credits.pocket.dice", 1, 10)
    c.integer(pocket["sides"], path + ".credits.pocket.sides", 2, 100)
    species(data, path, book)
    at = path + ".obligation"
    obligation = data["obligation"]
    object_at(obligation, "obligation", at)
    bands(obligation, at, "types", "twice")
    last = 0
    for i, row in enumerate(c.entries(obligation["party"], at + ".party")):
        where = f"{at}.party[{i}]"
        object_at(row, "party", where)
        size = c.integer(row["players"], where + ".players", 1, 99)
        c.require(size > last, where + ".players", "expected increasing party size")
        last = size
        c.integer(row["value"], where + ".value", 1, 100)
    for where, row in rows(obligation, "extras", at, 1, 8):
        c.reference(row["bonus"], ("xp", "credits"), where + ".bonus", "unknown bonus")
        c.integer(row["amount"], where + ".amount", 1, 999999)
        c.integer(row["cost"], where + ".cost", 1, 100)
    object_at(data["motivation"], "motivation", path + ".motivation")
    bands(data["motivation"], path + ".motivation", "categories", "both")
    stamp = digest([data, sorted(book.characteristics), sorted(book.skills), sorted(book.trees["talents"])])
    return dict(data, digest=stamp, picks=data.get("picks", dict(career=4, specialisation=2)))
