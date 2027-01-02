"""Core pp. 10–23. Only this game assigns roles and orders the pool changes."""
import hashlib
import json
import re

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
WEAPON_DICE = dict(accurate="boost", inaccurate="setback", cumbersome="difficulty")
ADJUSTMENTS = {
    "add_difficulty": "dif", "boost": "boo", "setback": "set",
    "upgrade_ability": "upa", "upgrade_difficulty": "upd",
    "downgrade_ability": "doa", "downgrade_difficulty": "dod",
    "remove_setback": "res", "remove_boost": "reb",
}
ADJUSTMENT_NAMES = {word: name for name, short in ADJUSTMENTS.items() for word in (name, short)}


def adjustment_list():
    return ", ".join(f"{name.replace('_', ' ')} ({short})" for name, short in ADJUSTMENTS.items())


def adjustments(text):
    """Accept either count order per pair. The build always applies the usual operation order."""
    values = dict.fromkeys(ADJUSTMENTS, 0)
    words = re.sub(r"\b(add|upgrade|downgrade|remove)\s+(ability|difficulty|boost|setback)\b", r"\1_\2",
                   (text or "").casefold().replace(",", " ")).split()
    if len(words) % 2:
        raise ValueError("Unpaired adjustment")
    for a, b in zip(words[::2], words[1::2]):
        count, word = (a, b) if a.isdecimal() else (b, a)
        name = ADJUSTMENT_NAMES.get(word)
        if not name or not count.isdecimal() or len(count) > len(str(LIMIT)):
            raise ValueError("Unknown adjustment or invalid count")
        values[name] += int(count)
        if values[name] > LIMIT:
            raise ValueError("Too many adjustments")
    return values


def short_name(label):
    return "".join(c for c in label.casefold() if c.isalpha())[:3]


def die_list(labels):
    return ", ".join(f"{label} ({short_name(label)})" for label in labels.values())


def digest(dice):
    return hashlib.sha256(json.dumps(dice, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def upgrade(plan, data, upgrades):
    from engine.text.i18n import render

    for role in upgrades:
        higher = "proficiency" if role == "ability" else "challenge"
        plan.replace(data.roles[role], data.roles[higher], 1, render("dest_title"), excess="add")


def typed(data, text):
    aliases = {short_name(label): key for key, label in data.labels.items()}
    return pool.parse(text, data.labels, LIMIT, aliases=aliases)


def negative(data, text):
    return any(key in (data.roles["difficulty"], data.roles["challenge"]) for key, _ in typed(data, text))


def build(data, subject, options, upgrades=()):
    from engine.text.i18n import render

    plan = pool.Build()
    kinds = data.roles
    if subject.kind == "pool":
        for key, count in typed(data, options["pool"]):
            plan.add(key, count, render("why_typed"))
    else:
        stat, rank = subject.parts["score"], subject.value
        plan.add(kinds["ability"], max(stat, rank), render("why_base"))
        plan.replace(kinds["ability"], kinds["proficiency"], min(stat, rank), render("why_training"),
                     excess="ignore")
    if ratings := options.get("negative"):
        plan.add(kinds["difficulty"], max(ratings), render("why_opponent"))
        plan.replace(kinds["difficulty"], kinds["challenge"], min(ratings), render("why_opponent"),
                     excess="ignore")
    elif subject.kind != "pool":
        level = data.difficulties[options["difficulty"]]
        plan.add(kinds["difficulty"], level["count"], level["label"])
    if n := options.get("add_difficulty"):
        plan.add(kinds["difficulty"], n, render("why_difficulty"))
    for role, count, label in options.get("weapon_dice", ()):
        plan.add(kinds[WEAPON_DICE[role]], count, label)
    if n := options.get("defence"):
        plan.add(kinds["setback"], n, render("fight_defence"))
    if n := options.get("load"):
        plan.add(kinds["setback"], n, render("gear_penalty"))
    if options.get("aid"):
        plan.add(kinds["boost"], 1, render("help_boost"))
    for role in ("boost", "setback"):
        if n := options[role]:
            plan.add(kinds[role], n, render("why_" + role))
    if n := options.get("fear_upgrades"):
        plan.replace(kinds["difficulty"], kinds["challenge"], n, render("fear_upgrade"), excess="add")
    changes = (("ability", "proficiency"), ("difficulty", "challenge"))
    for base, higher in changes:
        if n := options["upgrade_" + base]:
            plan.replace(kinds[base], kinds[higher], n, render("why_upgrade"), excess="add")
    upgrade(plan, data, upgrades)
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


def level_label(level):
    from engine.text.i18n import render

    if "fear" not in level:
        return level["label"]
    label = render("fear_level", name=level["fear"], count=level["count"])
    if level["upgrades"]:
        label += render("fear_modifier", name=level["upgrade"], count=level["upgrades"])
    return label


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
        basis = dict(score=subject.parts["score"], stat=subject.parts["stat"], rank=subject.value)
        intro.append(render("pool_basis", **basis, level=level_label(difficulty), n=difficulty["count"])
                     if difficulty else render("against_basis", **basis))
    if reason:
        intro.append(render("pool_reason", reason=reason))
    if difficulty and difficulty["impossible"]:
        intro.append(render("pool_impossible"))
    elif check:
        intro.append(render("pool_destiny"))
    return dict(kinds=data.labels, symbols=words, totals=net, blank=render("pool_blank"), intro=intro,
                spending=render("pool_spend" if check else "pool_pips"))


def roll(call, data, plan, labels, fixed=()):
    from engine.text.i18n import render

    dice = pool.throw(plan, data.kinds, call.dice)
    raw, net = pool.combine(dice, fixed, data.rules)
    if "result" in labels["totals"]:
        passed = net["result"] > 0
        key = "pool_pass" if passed else "pool_fail"
        outcome = dict(passed=passed, key=key, word=render(key))
    else:
        outcome = dict(passed=None, key=None, word="")
    return pool.to_record(pool.Reading(data.digest, call.rules.version, data.kinds, tuple(plan.trace),
                                       dice, fixed, data.rules.steps, raw, net, outcome, labels))
