"""Creation tables. A package is an ordered set of grants with choices."""
from __future__ import annotations

import re

KEYS = ("creation_constants", "origins", "factions", "duties", "roles", "faction_rolls")
NUMBERS = ("base", "dice", "sides", "pool", "minimum", "maximum", "increase", "skill_cap", "spec_cap",
           "keep", "arrange", "origin", "faction", "patron", "roll")
FIELDS = {
    "origins": {"book", "max", "suppress"},
    "factions": {"solars", "influence", "level", "contact", "redirect"},
    "duties": {"solars", "influence", "level", "contact", "faction"},
    "roles": {"automatic", "excludes", "unlock", "extra"},
}


def validate(data, check, stats, skills, talents):
    c = check
    rules = data.get("creation_constants")
    path = "creation_constants"
    c.require(isinstance(rules, dict), path, "expected constants")
    c.known(rules, {*NUMBERS, "requires", "restricted"}, path)
    for key in NUMBERS:
        c.number(rules.get(key), path+"."+key, 1)
    for key, choices in (("requires", talents.entries), ("restricted", skills)):
        c.choice(c.text(rules.get(key), path+"."+key), path+"."+key, choices)
    c.require(rules["minimum"] * len(stats) <= rules["pool"] <= rules["maximum"] * len(stats)
              and max(rules["skill_cap"], rules["spec_cap"]) <= 4 and rules["roll"] <= 100
              and rules["base"] + max(rules["maximum"], rules["dice"] * rules["sides"]) +
              2 * rules["increase"] <= 100, path, "impossible pool, dice or limits")
    specs = dict.fromkeys(s+":"+v["name"] for s, skill in skills.items() for v in skill["specialisations"])
    tables = {"creation_constants": rules}
    for table, allowed in FIELDS.items():
        rows = tables[table] = {}
        for i, row in enumerate(c.list(data.get(table), table)):
            p = f"{table}[{i}]"
            c.require(isinstance(row, dict), p, "expected an object")
            c.known(row, allowed | {"name", "id", "groups", "note"}, p)
            key = c.text(row.get("id"), p+".id", 80)
            c.require(re.fullmatch("[a-z0-9_-]+", key) and key not in rows, p, "invalid or duplicate id")
            c.text(row.get("name"), p+".name", 90)
            if "note" in row:
                c.text(row["note"], p+".note")
            rows[key] = row
            for flag in ("suppress", "contact", "redirect"):
                if flag in row:
                    c.boolean(row[flag], p+"."+flag)
            if table == "origins":
                c.choice(row.get("book"), p+".book", ("guide", "core"))
                c.number(row.get("max"), p+".max", 1)
            if table in ("duties", "factions"):
                if table == "duties":
                    c.choice(c.text(row.get("faction"), p), p+".faction", tables["factions"])
                c.text(row.get("influence"), p+".influence")
                c.number(row.get("level"), p+".level", 1)
                cash = row.get("solars")
                if isinstance(cash, list):
                    c.require(len(cash) == 2 and all(c.number(n, p+".solars", 1) <= 100 for n in cash),
                              p+".solars", "expected dice or a fixed amount")
                else:
                    c.number(cash, p+".solars")
            for flag in ("automatic", "excludes", "unlock"):
                if flag in row:
                    c.choice(c.text(row[flag], p), p+"."+flag, talents.entries)
            if "extra" in row:
                c.require("unlock" in row, p, "missing unlock")
                for name in c.list(row["extra"], p+".extra"):
                    c.choice(c.text(name, p), p+".extra", specs)
            if "unlock" in row:
                c.require("extra" in row, p, "missing extra options")
            for j, group in enumerate(c.list(row.get("groups"), p+".groups")):
                _group(c, group, f"{p}.groups[{j}]", stats, skills, specs, talents, rules)
    rolls = tables["faction_rolls"] = {}
    columns = [k for k, row in tables["origins"].items() if row["book"] == "core"] + ["guide"]
    for row in c.list(data.get("faction_rolls"), "faction_rolls"):
        p = "faction_rolls"
        c.require(isinstance(row, dict), p, "expected an object")
        c.known(row, {"column", "max", "faction"}, p)
        key = c.choice(row.get("column"), p+".column", columns)
        c.choice(c.text(row.get("faction"), p), p+".faction", tables["factions"])
        c.number(row.get("max"), p+".max", 1)
        rolls.setdefault(key, []).append(row)
    for name, rows in [("faction_rolls."+k, rolls.get(k, [])) for k in columns] + [
            ("origins."+book, [r for r in tables["origins"].values() if r["book"] == book])
            for book in ("core", "guide")]:
        ends = [r["max"] for r in rows]
        c.require(ends and ends == sorted(set(ends)) and ends[-1] == rules["roll"], name,
                  "expected increasing upper bounds covering the whole die")
    return tables


def _group(c, group, p, stats, skills, specs, talents, rules):
    c.require(isinstance(group, dict), p, "expected a grant")
    c.known(group, {"kind", "count", "options"}, p)
    kind = c.choice(group.get("kind"), p+".kind", ("stat", "skill", "spec", "talent", "kit", "item"))
    options = c.list(group.get("options"), p+".options")
    n = c.number(group.get("count"), p+".count", 1)
    cap = rules.get(kind+"_cap", 1)
    c.require(n <= len(options)*cap, p+".count", "too many picks")
    for option in options:
        c.text(option, p+".options", 90)
        if kind == "talent":
            for part in option.split("+"):
                key, _, fixed = part.partition(":")
                c.require(key in talents.entries and (not fixed or fixed in talents.options.get(key, {})),
                          p, "unknown talent or option")
        elif kind in ("stat", "skill", "spec"):
            c.choice(option, p, {"stat": stats, "skill": skills, "spec": specs}[kind])
    c.require(len(set(options)) == len(options), p, "duplicate choice")


def valid_details(tx, data, n, value, option, subject):
    """An option saved for a later taking cannot silently become a first taking (core p. 117)."""
    if not option and not subject:
        return True
    for part in value.split("+"):
        entry, _, fixed = part.partition(":")
        taking, = tx.execute("SELECT count(*)+1 FROM im_talents WHERE character_id=? AND entry=?",
                             (n, entry)).fetchone()
        if data.talents.entries[entry]["option"] and (not fixed or not option):
            if data.talents.valid_choice(entry, taking, fixed or option, subject):
                return True
    return False


def stored_problem(tx, data, n, *, only=None):
    """Validate only this character's saved steps, including incomplete details."""
    for step, result in tx.execute("SELECT step,result FROM im_creation_rolls WHERE character_id=? "
                                   "AND label='Roll '||step", (n,)):
        if result not in data.creation.get(step+"s", {}):
            return f"{step}s lacks saved roll {result!r}"
    for short, in tx.execute("SELECT short_name FROM im_parts WHERE character_id=?", (n,)):
        if short not in data.characteristics:
            return f"characteristics lacks saved part {short!r}"
    for step, key, duty, complete in tx.execute(
            "SELECT step,choice,duty,complete FROM im_steps WHERE character_id=?", (n,)):
        if step == "scores" or only and step != only:
            continue
        if step == "role" and not key and complete and tx.execute(
                "SELECT 1 FROM im_steps WHERE character_id=? AND step='role' AND method='prelude' AND xp=0",
                (n,)).fetchone():
            continue
        if step not in ("origin", "faction", "role") or key not in data.creation[step+"s"]:
            return f"{step}s lacks saved id {key!r}"
        if duty and (step != "faction" or data.creation["duties"].get(duty, {}).get("faction") != key):
            return f"duties lacks saved duty {duty!r} for {key!r}"
        table = "duties" if duty else step+"s"
        row = data.creation[table][duty or key]
        slots = []
        if auto := row.get("automatic"):
            slots.append((("talent", "held"), [auto]))
        for group in row["groups"]:
            kind = group["kind"]
            choices = group["options"] + (row.get("extra", []) if kind == "spec" else [])
            slots.extend([((kind,), choices)]*group["count"])
        if row.get("contact"):
            slots.append((("contact",), ["Contact"]))
        if row.get("redirect"):
            slots.append((("influence",), [v["influence"] for v in data.creation["factions"].values()]))
        expected = len(slots)
        slots.append((("permission",), ["GM permission"]))
        i = -1
        for i, (slot, kind, value, option, subject) in enumerate(tx.execute(
                "SELECT slot,kind,value,option,subject FROM im_picks WHERE character_id=? AND step=? ORDER BY slot",
                (n, step))):
            where = f"{table} {duty or key!r} on #{n}, pick {slot+1}"
            if slot != i or i >= len(slots) or kind not in slots[i][0] or value not in slots[i][1]:
                return f"{where} no longer accepts {kind} {value!r}"
            if kind == "talent" and not complete and not valid_details(tx, data, n, value, option, subject):
                return f"{where} lacks saved option {option!r} or subject for {value!r}"
        if complete and i+1 < expected:
            return f"{table} {duty or key!r} no longer matches saved picks for #{n}"
    return ""
