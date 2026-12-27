"""Private resistance subjects and percentile tables (core pp. 221–224)."""


def validate(data, check, skills, talents, uses):
    if "corruption" not in data:
        return None
    key = "corruption"
    cfg = data[key]
    check.require(isinstance(cfg, dict), key, "expected an object")
    check.known(cfg, {"skills", "special", "mutations", "malignancies", "limit", "burn",
                      "advantage", "bonus", "sl", "protected", "exposures", "aliases"}, key)
    for name in ("limit", "exposures"):
        check.text(cfg.get(name), key+"."+name)
    subjects = check.list(cfg.get("skills"), key+".skills", 2)
    check.require(len(subjects) == 2 and subjects[0] != subjects[1], key, "expected two distinct skills")
    for skill in subjects:
        check.require(check.text(skill, key+".skills", 40) in skills and not skills[skill]["restricted"],
                      key, "expected unrestricted resistance skills")
    if "special" in cfg:
        spec = check.text(cfg["special"], key+".special", 40)
        check.require(any(s["name"] == spec and not s["subject"] and not s["restricted"]
                          for s in skills[subjects[1]]["specialisations"]), key, "unknown specialisation")
    for field in ("advantage", "bonus", "protected"):
        if field in cfg:
            check.require(check.text(cfg[field], key+"."+field) in talents.entries, key, "unknown talent")
    if "bonus" in cfg or "sl" in cfg:
        check.number(cfg.get("sl"), key+".sl", 1)
        check.require("bonus" in cfg, key+".bonus", "give both bonus and sl")
    burn = check.text(cfg.get("burn"), key+".burn")
    check.require(burn in uses and uses[burn]["cost"] == "burn", key, "expected a listed Fate burn")
    names = set()
    for table in ("mutations", "malignancies"):
        high = 0
        for i, row in enumerate(check.list(cfg.get(table), key+"."+table, 100)):
            path = f"{key}.{table}[{i}]"
            check.require(isinstance(row, dict), path, "expected an object")
            check.known(row, {"max", "name", "summary", "extra"}, path)
            high = check.integer(row.get("max"), path+".max", high + 1)
            name = check.text(row.get("name"), path+".name", 60).casefold()
            check.require(name not in names, path, "duplicate name")
            names.add(name)
            check.text(row.get("summary"), path+".summary", 300)
            check.number(row.get("extra", 0), path+".extra")
        check.require(high == 100, key+"."+table, "expected percentile bounds ending at 100")
    aliases = cfg.get("aliases", {})
    check.require(isinstance(aliases, dict), key, "expected an alias map")
    seen = set(names)
    for alias, name in aliases.items():
        check.require(check.text(alias, key+".aliases", 60).casefold() not in seen, key, "duplicate alias")
        seen.add(alias.casefold())
        check.require(check.text(name, key+".aliases", 60).casefold() in names, key, "unknown alias target")
    for i, pair in enumerate(talents.mutations):
        for side in ("positive", "negative"):
            check.require(pair[side].casefold() in seen, f"talent_mutations[{i}].{side}",
                          "expected a Corruption chart name or alias")
    return cfg
