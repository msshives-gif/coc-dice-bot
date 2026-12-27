"""Patron installation errors locate entries without printing catalogue or campaign text."""
import json


def validate(data, check):
    if "patrons" not in data:
        return None
    p = data["patrons"]

    def name(value, path):
        check.text(value, path, 64)
        check.require(value not in ("<", ">"), path, "reserved menu key")
        return value

    def mapping(value, path, *, empty=False, fields=None):
        check.require(isinstance(value, dict) and (empty or value), path, "expected an object")
        for n, key in enumerate(value):
            where = f"{path}[{n}]"
            if fields is not None:
                check.require(key in fields, where, "unknown field")
            else:
                name(key, where)
        return value

    def names(value, path):
        seen = set()
        for n, item in enumerate(check.list(value, path)):
            where = f"{path}[{n}]"
            check.require(name(item, where) not in seen, where, "duplicate choice")
            seen.add(item)
        return seen

    mapping(p, "patrons", fields={"factions", "guide", "motivations", "demeanours", "boons", "liabilities",
                                  "home", "low", "high", "grades", "default", "extra", "mission_days",
                                  "test_sl_per_point"})
    if "test_sl_per_point" in p:
        check.integer(p["test_sl_per_point"], "patrons.test_sl_per_point", 1)
    for key in ("low", "high", "extra", "home"):
        check.integer(p.get(key), "patrons." + key)
    check.require(-999 <= p["low"] < 0 < p["home"] <= p["high"] <= 999, "patrons.low/home/high", "invalid bounds")
    check.require(0 <= p["extra"] <= 8, "patrons.extra", "invalid allowance")
    for key in ("motivations", "demeanours"):
        names(p.get(key), "patrons." + key)
    if "mission_days" in p:
        check.integer(p["mission_days"], "patrons.mission_days", 1)
    for n, pay in enumerate(mapping(p.get("grades"), "patrons.grades").values()):
        check.integer(pay, f"patrons.grades[{n}]", 0)
    check.require(name(p.get("default"), "patrons.default") in p["grades"], "patrons.default", "unknown grade")
    factions = mapping(p.get("factions"), "patrons.factions")
    guide = mapping(p.get("guide", {}), "patrons.guide", empty=True)
    core = factions.keys() - guide.keys()
    check.require(0 < len(core) <= 11, "patrons.factions", "expected up to eleven starting rows")
    contacts = 0
    for key in ("boons", "liabilities"):
        for n, entry in enumerate(mapping(p.get(key), "patrons." + key).values()):
            path = f"patrons.{key}[{n}]"
            mapping(entry, path, empty=True, fields={"pay", "contact", "changes", "adjust", "guide"})
            if "adjust" in entry:
                check.text(entry["adjust"], path + ".adjust", 120)
            if "guide" in entry:
                check.boolean(entry["guide"], path + ".guide")
            if "pay" in entry:
                check.integer(entry["pay"], path + ".pay")
            if "contact" in entry:
                contacts += 1
                field = path + ".contact"
                check.require(key == "boons" and 0 < check.integer(entry["contact"], field) <= p["high"]
                              and len(core) + contacts <= 11, field, "invalid contact or no space")
            changes = mapping(entry.get("changes", {}), path + ".changes", empty=True)
            for i, (faction, change) in enumerate(changes.items()):
                field = f"{path}.changes[{i}]"
                check.require(faction in core, field, "unknown Influence faction")
                check.integer(change, field)
    for n, (faction, duties) in enumerate(factions.items()):
        path = f"patrons.factions[{n}]"
        for i, grant in enumerate(mapping(duties, path).values()):
            field = f"{path}.duty[{i}]"
            check.require(name(grant, field) in p["boons"] and (faction in guide or not p["boons"][grant].get("guide")),
                          field, "unknown Duty Boon")
    for n, (faction, route) in enumerate(guide.items()):
        path = f"patrons.guide[{n}]"
        mapping(route, path, fields={"home", "paths"})
        check.require(faction in factions and p["extra"] > 0, path, "invalid alternative faction")
        check.require(name(route.get("home"), path + ".home") in core, path + ".home", "unknown faction")
        for i, options in enumerate(mapping(route.get("paths"), path + ".paths").values()):
            field = f"{path}.paths[{i}]"
            names(options, field)
            for j, item in enumerate(options):
                check.require(item in p["boons"] and item not in factions[faction].values(),
                              f"{field}[{j}]", "invalid path grant")
    return p


def stored_problem(conn, data):
    if data.patrons is None:
        return
    for campaign, phase, choices, secret in conn.execute(
            "SELECT campaign_id, phase, choices, gm_data FROM im_patrons"):
        try:
            kind = _incompatible(data.patrons, phase, json.loads(choices), json.loads(secret))
        except (TypeError, KeyError, ValueError, AttributeError, RecursionError):
            kind = "record"
        if kind:
            return f"patrons — campaign #{campaign} has an incompatible {kind}"


def _incompatible(data, phase, p, s):
    faction = p.get("faction")
    if "faction" in p and faction not in data["factions"]:
        return "faction"
    duties = data["factions"].get(faction, {})
    if "duty" in p and p["duty"] not in duties:
        return "Duty"
    if ("grant" in p or "duty" in p) and (p.get("grant") not in data["boons"]
                                           or duties.get(p.get("duty")) != p.get("grant")):
        return "Duty grant"
    route = data.get("guide", {}).get(faction)
    if p.get("alternative", bool(route)) != bool(route):
        return "route"
    if route and "motivation" in p and p["motivation"] not in route["paths"]:
        return "route choice"
    for key, values in (("boons", p["boons"]), ("liabilities", s["liabilities"])):
        for value in values:
            if value is None and key == "liabilities":
                continue
            if value not in data[key] or (not route and data[key][value].get("guide") and phase != "finished"):
                return key + " entry"
    if phase != "finished":
        if len(p["boons"]) > data["extra"]:
            return "Boon allowance"
        if route and p.get("locked") and not any(
                x in route["paths"][p["motivation"]] for x in p["boons"]):
            return "route grant"
    if "payment" in p and p["payment"] not in data["grades"]:
        return "grade"
