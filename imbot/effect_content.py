"""Optional instructions for the conditions and treatment tables (core pp. 214–219, 356–361)."""


def validate(data, stats, skills, difficulties, conditions, criticals, check):
    subjects = {"stat:"+k for k in stats} | {"skill:"+k for k in skills}
    subjects.update(f"spec:{name}:{s['name']}" for name, skill in skills.items()
                    for s in skill["specialisations"] if not s["subject"])
    targets = subjects | {"attack", "defence", "near", "far", "against", "against_melee", "ordinary", "manifesting"}

    def pair(values, path, allowed):
        check.require(isinstance(values, list) and len(values) == 2 and all(allowed(v) for v in values),
                      path, "expected a pair")

    def difficulty(v):
        return isinstance(v, str) and v in difficulties

    def instructions(row, path, include=False):
        if "play" not in row:
            return
        fields = {"advantage": (), "disadvantage": (), "fail": (), "blocked": (), "cap": (),
                  "difficulty": ("value",), "limit": ("value",), "note": (), "manual": (), "record": (),
                  "undefended": (), "critical": (), "damage": ("sides", "amount", "stop"), "gain": ("name", "once"),
                  "check": ("test", "difficulty", "failure", "success", "extra", "until", "once", "clear")}
        if include:
            fields["include"] = ("name",)
        for i, item in enumerate(check.list(row["play"], path, 32)):
            field = f"{path}.play[{i}]"
            check.require(isinstance(item, dict) and isinstance(item.get("op"), str) and item["op"] in fields,
                          field, "unknown instruction")
            op = item["op"]
            check.require(op != "record" or not include, field, "only a wound has a recorded summary")
            check.require(not item.get("clear") or include, field, "only a condition can clear on success")
            check.require(not item.get("once") or not include or op == "gain", field, "one check per wound")
            check.known(item, {"op", "on", "exclude", "when", "linger", *fields[op]}, field)
            for key in ("on", "exclude"):
                if key in item:
                    for target in check.list(item[key], field):
                        check.require(isinstance(target, str) and target in targets, field, "unknown trigger")
            if "when" in item or op in ("damage", "gain", "note", "manual", "check"):
                check.text(item.get("when"), field, 180)
            if "until" in item:
                check.optional(item["until"], field, 120)
            for key in ("stop", "once", "clear", "linger"):
                if key in item:
                    check.boolean(item[key], field)
            if op == "damage":
                check.require(("sides" in item) != ("amount" in item), field, "choose a die or fixed amount")
                check.require(check.integer(item.get("amount", item.get("sides")), field, 1) <= 1000,
                              field, "damage out of range")
            if op == "limit":
                check.require(check.integer(item.get("value"), field, 1) <= 100, field, "roll out of range")
            if op == "difficulty" or "difficulty" in item:
                check.require(difficulty(item.get("value" if op == "difficulty" else "difficulty")),
                              field, "unknown difficulty")
            if op == "check":
                check.require(isinstance(item.get("test"), str) and item["test"] in subjects, field, "unknown test")
            for key in ("name", "failure", "success", "extra"):
                if key in item or (key == "name" and op in ("include", "gain")):
                    check.require(isinstance(item.get(key), str) and item[key] in conditions, field, "unknown condition")

    for name, row in conditions.items():
        for step in row["steps"]:
            instructions(step, name, True)
    for key, row in criticals.items():
        instructions(row, key)
        if "care" in row:
            pair(row["care"], key, difficulty)
            check.require(row["needs_treatment"] and "care" in data, key, "no treatment configured")
    if "care" in data:
        care = data["care"]
        check.require(isinstance(care, dict) and set(care) == {
            "test", "fail", "skill", "bonus", "advances", "rest", "difficulty"}, "care", "invalid keys")
        for key, choices in (("test", subjects), ("fail", conditions), ("skill", skills), ("bonus", stats)):
            check.require(isinstance(care[key], str) and care[key] in choices, "care."+key, "unknown reference")
        check.integer(care["advances"], "care.advances", 0)
        pair(care["difficulty"], "care.difficulty", difficulty)
        pair(care["rest"], "care.rest", lambda n: type(n) is int and 0 < n <= 100)
    return any("play" in step for c in conditions.values() for step in c["steps"]) or any(
        "play" in c for c in criticals.values())
