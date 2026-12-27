"""Optional PSG 24–25, 38–39 tables. Reuse the installed creation graph."""
from engine.storage.content import entries, fields, integer, reference, require, text, unique

KEYS = {
    "root.downtime": "save ports courses service",
    "root.downtime.ports[]": "name dice sides rate convert die plus",
    "root.downtime.courses[]": "tier years cost",
    "root.downtime.service": "career years cost fixed stat shift success failure expert",
}


def shape(row, path, key):
    keys = KEYS["root.downtime" + key].split()
    fields(row, keys, path, required=keys, indexed=True)


def validate(raw, book):
    root = "root.downtime"
    shape(raw, root, "")
    require(book.creation is not None, root, "install the creation skill graph first")
    reference(raw["save"], book.saves, root + ".save", "unknown Save")
    names = set()
    for i, port in enumerate(entries(raw["ports"], root + ".ports", 25)):
        path = f"{root}.ports[{i}]"
        shape(port, path, ".ports[]")
        text(port["name"], path + ".name", 32, forbidden="@")
        unique(names, port["name"], path + ".name", "duplicate port")
        integer(port["dice"], path + ".dice", 1, 10)
        integer(port["sides"], path + ".sides", 2, 100)
        integer(port["rate"], path + ".rate", 1, 1000000)
        integer(port["convert"], path + ".convert", 0, 10)
        integer(port["die"], path + ".die", 2 if port["convert"] else 0, 100 if port["convert"] else 0)
        require(type(port["plus"]) is bool and (port["convert"] or not port["plus"]),
                path + ".plus", "expected a boolean, false for all")
    tiers = book.creation["tiers"]
    courses = entries(raw["courses"], root + ".courses", len(tiers))
    require(len(courses) == len(tiers), root + ".courses", "one course per tier")
    for i, item in enumerate(courses):
        path = f"{root}.courses[{i}]"
        shape(item, path, ".courses[]")
        require(item["tier"] == tiers[i], path + ".tier", "follow creation tier order")
        integer(item["years"], path + ".years", 1, 100)
        integer(item["cost"], path + ".cost", 1, 999999999)
    item, path = raw["service"], root + ".service"
    shape(item, path, ".service")
    reference(item["career"], book.classes, path + ".career", "unknown class")
    reference(item["stat"], book.stats, path + ".stat", "unknown Stat")
    require(len(book.stats) > 1, path, "need another Stat")
    integer(item["years"], path + ".years", 1, 100)
    integer(item["cost"], path + ".cost", 0, 0)
    integer(item["shift"], path + ".shift", 1, 999)
    for key in ("success", "failure", "expert"):
        integer(item[key], path + "." + key, 1, 2)
    fixed = entries(item["fixed"], path + ".fixed", 5)
    for i, code in enumerate(fixed):
        reference(code, book.skills, f"{path}.fixed[{i}]", "unknown skill")
        require(book.skills[code]["tier"] == tiers[0] and code not in fixed[:i],
                f"{path}.fixed[{i}]", "expected distinct first tier skills")
    require(book.classes[item["career"]].get("training") == fixed[0], path + ".fixed",
            "start with the skill linked to the class response")
    return raw
