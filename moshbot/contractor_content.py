"""Optional hiring profiles and independent motives (PSG 40–41)."""
from engine.storage.content import entries, fields, integer, require, text, unique


KEYS = {
    "root.contractors": "hire motivations loyalty hazard raise extreme",
    "root.contractors.hire[]": "from to name salary combat instinct wounds",
    "root.contractors.motivations[]": "face name",
    "root.contractors.loyalty": "dice sides add",
    "root.contractors.hazard": "dice sides",
    "root.contractors.extreme[]": "dice sides",
}


def shape(row, key, index=None):
    path = "root.contractors" + key
    keys = KEYS[path + ("[]" if index is not None else "")].split()
    if index is not None:
        path += f"[{index}]"
    fields(row, keys, path, required=keys, indexed=True)
    return path


def pool(item, key, index=None):
    path = shape(item, key, index)
    integer(item["dice"], path + ".dice", 1, 10)
    integer(item["sides"], path + ".sides", 2, 100)
    return path


def validate(raw):
    path = shape(raw, "")
    names, faces = set(), set()
    for i, row in enumerate(entries(raw["hire"], path + ".hire", 100)):
        here = shape(row, ".hire", i)
        integer(row["from"], here + ".from", 0, 99)
        integer(row["to"], here + ".to", row["from"], 99)
        span = range(row["from"], row["to"] + 1)
        require(faces.isdisjoint(span), here, "overlapping faces")
        faces.update(span)
        text(row["name"], here + ".name", 32, forbidden="@")
        unique(names, row["name"], here + ".name", "duplicate occupation")
        for key in ("combat", "instinct", "wounds", "salary"):
            integer(row[key], here + "." + key, int(key == "wounds"), 999999999 if key == "salary" else 99)
    require(len(faces) == 100, path + ".hire", "cover every face")
    motives = {}
    for i, row in enumerate(entries(raw["motivations"], path + ".motivations", 100, empty=True)):
        here = shape(row, ".motivations", i)
        face = integer(row["face"], here + ".face", 0, 99)
        require(face not in motives, here, "duplicate face")
        motives[face] = text(row["name"], here + ".name", 100, forbidden="@")
    require(len(motives) in (0, 100), path + ".motivations", "cover every face or leave empty")
    loyalty = raw["loyalty"]
    here = pool(loyalty, ".loyalty")
    integer(loyalty["add"], here + ".add", -loyalty["dice"], 99 - loyalty["dice"] * loyalty["sides"])
    hazard = raw["hazard"]
    here = pool(hazard, ".hazard")
    require(hazard["dice"] * hazard["sides"] <= 999, here, "maximum exceeds months option")
    integer(raw["raise"], path + ".raise", 1, 99)
    pools = set()
    for i, item in enumerate(entries(raw["extreme"], path + ".extreme", 2, empty=True)):
        here = pool(item, ".extreme", i)
        key = item["dice"], item["sides"]
        require(key not in pools, here, "duplicate pool")
        pools.add(key)
    return dict(raw, motivations=motives)
