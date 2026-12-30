"""Private tree drawings. Each possible edge is encoded once, in reading order."""
import re

from engine.storage import content as c
from eotebot.dice import digest
from eotebot.progress_data import named
from eotebot.trees import connected, links

FIELDS = {
    "careers": ("key", "label", "skills"),
    "specialisations": ("key", "label", "career", "skills", "rows", "right", "down"),
    "talents": ("key", "label", "ranked", "activation"),
}


def known(where, key):
    if where == "root.trees":
        return key in FIELDS
    group = where.removeprefix("root.trees.").split("[", 1)[0]
    return key in FIELDS.get(group, ())


def vector(values, length, path):
    c.require(len(c.entries(values, path)) == length, path, f"expected {length} entries")
    return enumerate(values)


def skills(keys, size, path, installed):
    seen = set()
    for i, key in vector(keys, size, path):
        at = f"{path}[{i}]"
        c.reference(key, installed, at, "unknown skill")
        c.unique(seen, key, at, "repeated skill")


def drawing(path, tree, talents):
    for field, height, width in (("rows", 5, 4), ("right", 5, 3), ("down", 4, 4)):
        where = path + "." + field
        for i, row in vector(tree[field], height, where):
            for j, value in vector(row, width, f"{where}[{i}]"):
                at = f"{where}[{i}][{j}]"
                if field == "rows":
                    c.reference(value, talents, at, "unknown talent")
                else:
                    c.integer(value, at, 0, 1)
    graph = links(tree)
    reached = connected(graph, set(graph))
    for box in graph:
        r, col = divmod(box - 1, 4)
        c.require(box in reached, f"{path}.rows[{r}][{col}]", "no path to the top")


def validate(data, book):
    path = "root.trees"
    c.require(book.advancement, path, "tree prices need the advancement table")
    c.fields(data, FIELDS, path, required=FIELDS, indexed=True)
    tables = {}
    for group, fields in FIELDS.items():
        table = tables[group] = {}
        for at, code, row in named(data[group], f"{path}.{group}", fields):
            label = row["label"]
            if group == "specialisations":
                c.require("," not in label, at + ".label", "unexpected comma")
            derived = re.sub("[^a-z0-9]+", "_", label.lower()).strip("_")[:30]
            c.require(code == derived, at + ".key", "key does not match label")
            table[code] = row
    for i, item in enumerate(data["talents"]):
        at = f"{path}.talents[{i}]"
        c.boolean(item["ranked"], at + ".ranked")
        c.reference(item["activation"], ("active", "passive"), at + ".activation", "unknown activation")
    for i, item in enumerate(data["careers"]):
        skills(item["skills"], 8, f"{path}.careers[{i}].skills", book.skills)
    for i, tree in enumerate(data["specialisations"]):
        at = f"{path}.specialisations[{i}]"
        c.reference(tree["career"], tables["careers"], at + ".career", "unknown career")
        skills(tree["skills"], 4, at + ".skills", book.skills)
        drawing(at, tree, tables["talents"])
    used = {tree["career"] for tree in data["specialisations"]}
    for i, item in enumerate(data["careers"]):
        c.require(item["key"] in used, f"{path}.careers[{i}]", "missing specialisation")
    return dict(tables, digest=digest([data, sorted(book.skills)]))
