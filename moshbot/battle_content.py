"""Optional ship combat settings. SBT 32–35."""
import re

from engine.storage.content import entries, fields, integer, require, unique

OUTPUT = re.compile(r"[0-9]{1,3}|(?:[1-9]|10)d(?:[2-9]|[1-9][0-9]|100)")
KEYS = {
    "root.ships.battle": "ranges reach failure fumble critical class_step morale",
    "root.ships.battle.ranges[]": "name evade",
}


def validate(data):
    path = "ships.battle"
    keys = KEYS["root." + path].split()
    fields(data, keys, path, required=keys, indexed=True)
    rows = entries(data["ranges"], path + ".ranges", 25)
    require(len(rows) >= 2, path, "at least two bands")
    names = set()
    for i, row in enumerate(rows):
        key = f"{path}.ranges[{i}]"
        fields(row, ("name", "evade"), key, required=("name", "evade"), indexed=True)
        name = row["name"]
        require(isinstance(name, str) and re.fullmatch("[a-z]{1,24}", name), key, "lowercase band name")
        unique(names, name, key)
        integer(row["evade"], key + ".evade", 1, 9999)
    require(any(data["reach"] == r["name"] for r in rows), path + ".reach", "unknown band")
    for key, low, high in (("failure", 1, 999), ("fumble", 1, 999), ("critical", 2, 99),
                           ("class_step", 1, 9), ("morale", 2, 100)):
        integer(data[key], path + "." + key, low, high)
