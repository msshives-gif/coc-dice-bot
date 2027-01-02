"""Private tables for personal combat. All references use keys, including the engaged modifiers."""
from dataclasses import dataclass
import re
from engine.text.names import fold
from engine.storage import content as checks
from engine.storage.content import check_saved, reference, require
from eotebot.dice import digest, short_name
from eotebot.progress_data import DETAILS, details, named


FIELDS = {
    "weapons": "key label skill damage adds rating band qualities encumbrance price",
    "skills": "key kind short engaged",
    "bands": "key label order difficulty short",
    "qualities": "key label ranked active cost role short activation notice",
    "injuries": "key label low high severity kind effect",
}
ACTIVATIONS = ("standard", "miss_only", "miss_price", "size", "repeat", "manual")
MEMBERS = (*FIELDS, "close", "damage")
WEAPON_OPTIONS = (*DETAILS, "stun_setting", "stun_no_pierce", "stun_half", "notices", "unarmed")
WEAPON_NOTICES = ("organic", "minimum", "unstable", "tripod", "cock", "missile", "timer", "empty",
                  "hidden", "bind", "flame", "hands", "brawl")
UNRANKED = ("stun_damage", "superior", "inferior")
ROLES = ("pierce", "breach", "vicious", "accurate", "inaccurate", "cumbersome", *UNRANKED, "none")


@dataclass(frozen=True)
class Combat:
    skills: dict
    bands: dict
    qualities: dict
    injuries: tuple
    close: str
    damage: str
    digest: str
    weapons: dict


def spelling(names, path, key, label, short=None, problem="ambiguous abbreviation"):
    short = short_name(label) if short is None else short
    require(isinstance(short, str) and len(short) == 3 and short.isalpha() and short == short.casefold(),
            path + ".label", "expected three letters")
    for word in (key, key.replace("_", " "), label.casefold(), short):
        alias = fold(word)
        require(alias and names.setdefault(alias, key) == key, path + ".label", problem)


def known(where, key):
    if where == "root.combat":
        return key in MEMBERS
    member = where.split(".")[2].split("[")[0]
    if member == "weapons" and where.endswith((".qualities", ".unarmed")):
        return True  # Dynamic keys checked against the installed qualities.
    if member == "weapons" and key in WEAPON_OPTIONS:
        return True
    return key in FIELDS.get(member, "").split()


def rows(raw, name, cap):
    path = "root.combat." + name
    fields = FIELDS[name].split()
    required = [field for field in fields if name == "skills" or field not in ("short", "activation", "notice", "role")]
    names = {}
    for i, row in enumerate(checks.entries(raw[name], path, cap=cap)):
        here = f"{path}[{i}]"
        checks.fields(row, fields, here, required=required, indexed=True)
        key = checks.text(row["key"], here + ".key", 30)
        require(key.isascii() and key.isidentifier() and key.islower() and key[0].isalpha(),
                here + ".key", "expected a short lowercase identifier")
        require(key not in names, here, "duplicate key")
        names[key] = key
        if name != "skills":
            label = checks.text(row["label"], here + ".label", 32, forbidden="@*`|<>,")
            if name != "injuries":
                require("  " not in label and not any(c.isdecimal() for c in label), here, "ambiguous label")
                spelling(names, here, key, label, row.get("short"))
        yield here, key, row

    if name in ("bands", "qualities"):
        # Check after all rows, since the shorter name might occur last.
        ranked = {r["key"] for r in raw[name] if r.get("ranked")}
        for alias in names:
            base, _, digits = alias.rpartition(" ")
            if base in names:
                if name == "bands":
                    ambiguous = re.fullmatch(r"[0-9]{1,9}", digits)
                else:
                    ambiguous = names[base] in ranked and re.fullmatch(r"[1-9][0-9]?", digits)
                require(not ambiguous, path, "ambiguous numeric suffix")


def validate(raw, skills, levels, stats, soak):
    path = "root.combat"
    checks.fields(raw, MEMBERS, path, required=set(MEMBERS) - {"weapons"}, indexed=True)
    ordinary = {k: v for k, v in levels.items() if not v["impossible"] and "fear" not in v}

    def level(key, where):
        return reference(key, ordinary, where, "unknown combat difficulty")

    close = level(raw["close"], path + ".close")
    stat = reference(raw["damage"], stats, path + ".damage", "unknown damage characteristic")
    bands = {}
    order = set()
    for here, key, row in rows(raw, "bands", 5):
        index = checks.integer(row["order"], here + ".order", 0, 4)
        require(index not in order, here, "repeated band order")
        order.add(index)
        level(row["difficulty"], here + ".difficulty")
        bands[key] = row
    require(len(order) == 5, path + ".bands", "expected five bands")
    bands = dict(sorted(bands.items(), key=lambda item: item[1]["order"]))
    selected, names = {}, {}
    for here, key, row in rows(raw, "skills", 10):
        reference(key, skills, here + ".key", "unknown skill")
        label = skills[key]["label"]
        spelling(names, here, key, label, row["short"])
        kind = reference(row["kind"], ("close", "ranged"), here + ".kind", "invalid skill kind")
        if row["engaged"] is not None:
            level(row["engaged"], here + ".engaged")
            require(kind == "ranged", here, "unexpected ranged modifier")
        selected[key] = dict(row, label=label)
    require({r["kind"] for r in selected.values()} == {"close", "ranged"}, path + ".skills",
            "expected close and ranged skills")
    qualities, roles = {}, set()
    for here, key, row in rows(raw, "qualities", 40):
        row = {"role": "none", **row}
        role = reference(row["role"], ROLES, here + ".role", "unknown quality role")
        active = checks.boolean(row["active"], here + ".active")
        ranked = checks.boolean(row["ranked"], here + ".ranked")
        if active:
            require("activation" in row, here + ".activation", "missing field")
            reference(row["activation"], ACTIVATIONS, here + ".activation", "unknown activation rule")
            checks.integer(row["cost"], here + ".cost", 1, 20)
        else:
            require("activation" not in row, here + ".activation", "passive quality with activation")
            require(row["cost"] is None, here, "passive quality with cost")
        if "notice" in row:
            reference(row["notice"], ("autofire", "uses", "rounds", "blast", "ion"),
                      here + ".notice", "unknown quality notice")
        if role != "none":
            require(not active and ranked == (role not in UNRANKED) and role not in roles,
                    here, "invalid or repeated automatic quality")
            roles.add(role)
        qualities[key] = row
    injuries = []
    for here, key, row in rows(raw, "injuries", 100):
        low = checks.integer(row["low"], here + ".low", 1)
        if row["high"] is not None:
            checks.integer(row["high"], here + ".high", low)
        kind = reference(row["kind"], ("injury", "dying", "death"), here + ".kind", "unknown injury kind")
        if kind != "death" or row["severity"] is not None:
            level(row["severity"], here + ".severity")
        checks.text(row["effect"], here + ".effect", 120, forbidden="@*`|<>")
        injuries.append(dict(row, severity_label=ordinary.get(row["severity"], {}).get("label")))
    injuries.sort(key=lambda r: r["low"])
    require(injuries[0]["low"] == 1 and injuries[-1]["high"] is None and
            all(a["high"] == b["low"] - 1 for a, b in zip(injuries, injuries[1:])),
            path + ".injuries", "expected continuous totals from one with an open last interval")
    return Combat(selected, bands, qualities, tuple(injuries), close, stat,
                  digest([raw, skills, ordinary, stats, soak]),
                  weapon_list(raw.get("weapons", []), selected, bands, qualities))


def weapon_list(items, skills, bands, qualities):
    result = {}
    path = "root.combat.weapons"
    checks.entries(items, path, empty=True)
    for here, code, row in named(items, path, FIELDS["weapons"].split(), WEAPON_OPTIONS):
        details(row, here)
        stun = checks.boolean(row.get("stun_setting", False), here + ".stun_setting")
        omit = checks.boolean(row.get("stun_no_pierce", False), here + ".stun_no_pierce")
        half = checks.boolean(row.get("stun_half", False), here + ".stun_half")
        require(not (half or omit) or stun, here, "expected stun setting")
        notices = checks.entries(row.get("notices", []), here + ".notices", empty=True)
        for i, key in enumerate(notices):
            reference(key, WEAPON_NOTICES, f"{here}.notices[{i}]", "unknown weapon notice")
        checks.text(row["label"], here + ".label", 45, forbidden="@*`|<>")
        skill = reference(row["skill"], skills, here + ".skill", "unknown combat skill")
        band = reference(row["band"], bands, here + ".band", "unknown band")
        adds = checks.boolean(row["adds"], here + ".adds")
        close = skills[skill]["kind"] == "close"
        require(not adds or close, here, "unexpected damage bonus")
        require(not close or bands[band]["order"] == 0, here, "expected close range")
        checks.integer(row["damage"], here + ".damage", 0, 9999)
        checks.integer(row["rating"], here + ".rating", 0, 99)
        for key in ("encumbrance", "price"):
            checks.integer(row[key], here + "." + key, 0, 999999999)
        tags = {}
        for field in ("qualities", "unarmed"):
            ranks = row.get(field, {})
            require(isinstance(ranks, dict), here + "." + field, "expected ranks by key")
            for index, (key, rank) in enumerate(ranks.items()):
                at = f"{here}.{field}[{index}]"
                reference(key, qualities, at, "unknown quality")
                ranked = qualities[key]["ranked"]
                checks.integer(rank, at, 1 if ranked else 0, 99 if ranked else 0)
                tags[key] = max(rank, tags.get(key, 0))
        if row.get("unarmed"):
            require(close, here, "expected close skill")
            notices = [*notices, "brawl"]
        row = dict(row, qualities=tags, notices=list(dict.fromkeys(notices)))
        if stun:
            key = next((k for k, q in qualities.items() if q["role"] == "stun_damage"), None)
            require(key and key not in tags, here, "expected separate stun damage quality")
            tags = {**tags, key: 0}
        require(len(", ".join(k + (f" {v}" if v else "") for k, v in tags.items())) <= 180,
                here + ".qualities", "too long for editor")
        result[code] = row
    return result


def saved(conn, path, data):
    for query, group in (("SELECT skill FROM eote_weapons", "skills"),
                         ("SELECT band FROM eote_weapons", "bands"),
                         ("SELECT j.key FROM eote_weapons w, json_each(w.qualities) j", "qualities")):
        check_saved(conn, path, query, getattr(data.combat, group, {}),
                    "root.combat." + group + " lacks a saved code")
