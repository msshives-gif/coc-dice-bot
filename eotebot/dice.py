"""Core pp. 10–23. Only this game assigns roles and orders the pool changes."""
import hashlib
import json

from engine.rolling import pool


ROLES = dict(boost=6, setback=6, ability=8, difficulty=8, proficiency=12, challenge=12, force=12)
SYMBOLS = ("success", "failure", "advantage", "threat", "triumph", "despair", "light", "dark")
RULES = (
    ("also", "triumph", "success", 1),
    ("also", "despair", "failure", 1),
    ("cancel", "success", "failure", "result"),
    ("cancel", "advantage", "threat", "effects"),
)
LIMIT = 20
COUNTS = ("boost", "setback", "upgrade_ability", "upgrade_difficulty", "downgrade_ability",
          "downgrade_difficulty", "remove_setback", "remove_boost")


def digest(dice):
    return hashlib.sha256(json.dumps(dice, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def build(data, subject, options):
    from engine.text.i18n import render

    plan = pool.Build()
    if subject.kind == "pool":
        for key, count in pool.parse(options["pool"], data.labels, LIMIT):
            plan.add(key, count, render("why_typed"))
        return plan
    stat, rank = subject.parts["score"], subject.value
    level = data.difficulties[options["difficulty"]]
    kinds = data.roles
    plan.add(kinds["ability"], max(stat, rank), render("why_base"))
    plan.replace(kinds["ability"], kinds["proficiency"], min(stat, rank), render("why_training"),
                 excess="ignore")
    plan.add(kinds["difficulty"], level["count"], level["label"])

    for role in ("boost", "setback"):
        if n := options[role]:
            plan.add(kinds[role], n, render("why_" + role))
    changes = (("ability", "proficiency"), ("difficulty", "challenge"))
    for base, higher in changes:
        if n := options["upgrade_" + base]:
            plan.replace(kinds[base], kinds[higher], n, render("why_upgrade"), excess="add")
    for base, higher in changes:
        if n := options["downgrade_" + base]:
            plan.replace(kinds[higher], kinds[base], n, render("why_downgrade"), excess="ignore")
    for role in ("setback", "boost"):
        if n := options["remove_" + role]:
            plan.remove(kinds[role], n, render("why_remove"))
    return plan


def explain(trace, labels):
    from engine.text.i18n import render

    for step in trace:
        source = labels[step.kind]
        if step.action == "replace":
            changed = step.count - step.ignored - step.added
            if step.added:
                yield render("pool_extra", why=step.why, n=step.added, die=source)
            if changed:
                yield render("pool_convert", why=step.why, n=changed, base=source,
                             target=labels[step.target])
        elif step.count != step.ignored:
            yield render("pool_change", why=step.why, n=step.count - step.ignored, die=source)
        if step.ignored:
            yield render("pool_ignored", why=step.why, n=step.ignored, die=source)


def has_verdict(dice, kinds):
    """Use all possible faces, so a blank on a check still fails (pp. 23, 278)."""
    return any(symbol in ("success", "failure", "triumph", "despair")
               for die in dice for face in kinds[die.kind].faces for symbol, _ in face)


def labels_for(data, plan, subject, difficulty, reason):
    from engine.text.i18n import render

    words = {key: render("symbol_" + key) for key in SYMBOLS}
    net = {"result": [words["success"], words["failure"]],
           "effects": [words["advantage"], words["threat"]]}
    force = any(s.kind == data.roles["force"] for s in plan.slots)
    for key in SYMBOLS[4:] if force else SYMBOLS[4:6]:
        net[key] = [words[key], words[key]]
    intro = [subject.label]
    check = subject.kind == "skill" or has_verdict(plan.slots, data.kinds)
    if not check:
        net.pop("result")
        if all(s.kind == data.roles["force"] for s in plan.slots):
            net = {key: net[key] for key in ("light", "dark")}
    if subject.kind == "skill":
        intro.append(render("pool_basis", score=subject.parts["score"], stat=subject.parts["stat"],
                            rank=subject.value, level=difficulty["label"], n=difficulty["count"]))
    if reason:
        intro.append(render("pool_reason", reason=reason))
    if difficulty and difficulty["impossible"]:
        intro.append(render("pool_impossible"))
    elif check:
        intro.append(render("pool_destiny"))
    return dict(kinds=data.labels, symbols=words, totals=net, blank=render("pool_blank"), intro=intro,
                spending=render("pool_spend" if check else "pool_pips"))


def roll(call, data, plan, labels):
    from engine.text.i18n import render

    dice = pool.throw(plan, data.kinds, call.dice)
    raw, net = pool.combine(dice, (), data.rules)
    if "result" in labels["totals"]:
        passed = net["result"] > 0
        key = "pool_pass" if passed else "pool_fail"
        outcome = dict(passed=passed, key=key, word=render(key))
    else:
        outcome = dict(passed=None, key=None, word="")
    return pool.to_record(pool.Reading(data.digest, call.rules.version, data.kinds, tuple(plan.trace),
                                       dice, (), data.rules.steps, raw, net, outcome, labels))
