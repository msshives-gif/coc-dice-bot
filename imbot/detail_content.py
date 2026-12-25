"""Private suggestions, kit links and additional equipment. No saved drafts are read here."""

KEYS = ("detail_charts", "detail_dice", "questions", "archetypes", "implants", "supplies",
        "kit_entries", "manual_loads", "kit_bundles", "kit_uses", "manual_results")
CHARTS = ("name", "eyes", "colour", "style", "feature", "bond", "short", "long", "omen")


def validate(data, c, armoury):
    def rows(key, fields):
        for i, r in enumerate(c.list(data.get(key), key)):
            path = f"{key}[{i}]"
            c.require(isinstance(r, dict) and set(r) == set(fields.split()), path, "check fields: "+fields)
            yield r, path

    seen = set()
    for r, p in rows("detail_charts", "title group rows repeat"):
        c.choice(r["group"], p, CHARTS)
        seen.add(r["group"])
        c.text(r["title"], p, 40)
        last = 0
        for row in c.list(r["rows"], p):
            c.require(isinstance(row, dict) and set(row) == {"max", "text"}, p, "expected max and text")
            last = c.number(row["max"], p, last+1)
            c.text(row["text"], p, 70 if r["group"] == "name" else 150)
        ceiling = c.number(r["repeat"], p)
        c.require(last == 100 and (not ceiling or len(r["rows"]) > 1 and ceiling < r["rows"][-1]["max"]
                  and any(x["max"] == ceiling for x in r["rows"])), p, "check chart coverage and repeat limit")
    c.require(set(CHARTS) == seen, "detail_charts", "missing chart group")
    seen.clear()
    for r, p in rows("detail_dice", "title group base dice sides"):
        c.choice(r["group"], p, ("age", "height"))
        seen.add(r["group"])
        c.text(r["title"], p, 40)
        c.number(r["base"], p)
        for key in ("dice", "sides"):
            c.require(c.number(r[key], p, 1) <= 100, p, "too large")
    c.require(len(seen) == 2, "detail_dice", "missing formula group")
    for q in c.list(data.get("questions"), "questions", cap=25):
        c.text(q, "questions", 45)
    for r, p in rows("archetypes", "name origin faction role"):
        for value in r.values():
            c.text(value, p, 80)
    ends = {r["max"] for r in data["talent_mutations"]}
    for r, p in rows("manual_results", "side max"):
        c.choice(r["side"], p, ("positive", "negative"))
        c.require(c.number(r["max"], p, 1) in ends, p, "unknown roll boundary")
    c.require(len(armoury["availability"]) >= 2, "availability", "expected starting availability bands")
    for r, p in (*rows("implants", "name cost availability"), *rows("supplies", "name cost availability")):
        c.text(r["name"], p, 60)
        c.number(r["cost"], p, 1)
        c.choice(r["availability"], p, armoury["availability"])
    c.names(data.get("manual_loads"), "manual_loads", armoury["weapons"])
    links = {}
    for r, p in rows("kit_entries", "name section entry qualities mod"):
        name = c.text(r["name"], p, 100)
        c.require(name not in links, p, "duplicate kit name")
        section = c.choice(r["section"], p, ("weapons", "armour", "gear"))
        c.choice(c.text(r["entry"], p), p, armoury[section])
        c.names(r["qualities"], p, armoury["qualities"])
        if r["mod"] != "":
            c.require(section == "weapons", p, "modification without weapon")
            c.choice(c.text(r["mod"], p), p, armoury["modifications"])
        links[name] = r
    for name in c.list(data.get("kit_bundles"), "kit_bundles"):
        parts = c.text(name, "kit_bundles", 100).split(" + ")
        c.require(len(parts) > 1 and all(k in links for k in parts), "kit_bundles", "unknown kit part")
    for r, p in rows("kit_uses", "name count"):
        name = c.choice(c.text(r["name"], p), p, links)
        c.require(links[name]["section"] == "gear", p, "expected gear")
        c.number(r["count"], p, 1)
    return {**{key: data[key] for key in KEYS}, "kit_entries": links}
