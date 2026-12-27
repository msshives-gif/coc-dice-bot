"""Read optional roll instructions once, before the throw. A replay uses only that snapshot."""
from dataclasses import replace

from engine.table import audience
from engine.table.records import Need, Offer, Outcome, Viewer
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot import card_profiles, combatants, sheet
from imbot.wounds import bonus
from imbot.content import content

AGAINST = {"against", "against_melee", "near", "far"}
DUE = {"gain", "damage", "check"}
PRIVATE = {"record", "manual", "duration", "note"}


def sources(tx, character):
    """Include a linked condition only once, even if it also has its own row (pp. 356–357)."""
    rows = sheet.conditions(tx, character)
    seen = {row[1] for row in rows}

    def expand(name, grade):
        for rule in content().conditions[name]["steps"][grade-1].get("play", ()):
            if rule["op"] != "include":
                yield dict(rule, origin=name) if rule["op"] == "disadvantage" else rule
            elif rule["name"] not in seen:
                seen.add(rule["name"])
                yield from expand(rule["name"], 1)

    for row, name, grade, _, until, _ in rows:
        item = content().conditions[name]
        if "play" in item["steps"][grade-1]:
            yield "condition", row, sheet.condition_label(name, grade), until or item["until"], list(expand(name, grade))
    for row, location, _, entry, treated, _ in sheet.criticals(tx, character):
        item = content().critical_wounds[entry]
        if "play" in item:
            # Treatment is not recovery from an injury (pp. 216–218, 356).
            rules = [r for r in item["play"] if not treated or r.get("linger")]
            yield "critical", row, item["name"], "", [dict(r, when=item["effects"]) if r["op"] == "record"
                                                    else r for r in rules]


def match_keys(subject, attack, answer):
    parts = subject.parts
    keys = {subject.key, parts.get("kind", "ordinary")}
    if "specialisation" in parts:
        parent = "skill:" + parts["parent"]
        keys.update((parent, "spec:" + parts["parent"] + ":" + parts["specialisation"]))
    if attack:
        keys.add("attack")
    if answer:
        keys.discard("attack")
        keys.add("defence")
        if subject.kind == "typed":
            names = content().combat["defence"]
            if answer["weapon"]:
                keys.add("skill:" + names["melee"])
            else:
                keys.update(("skill:" + names["dodge"], "spec:" + names["dodge"] + ":" + names["dodge_specialisation"]))
    return keys


def subject_label(key):
    kind, name, *rest = key.split(":")
    if kind == "stat":
        return content().characteristics[name]
    return sheet.special_label(name, rest[0], "") if rest else name


def matching(tx, character, keys, *, target=False):
    # Core pp. 186, 356–357. Only condition Disadvantage follows a skill's
    # characteristic. Keep the exact test keys for care checks and other rules.
    stats = {"stat:" + content().skills[key.split(":")[1]]["characteristic"]
             for key in keys if key.startswith(("skill:", "spec:"))}
    for source, row, label, until, rules in sources(tx, character):
        applied = set()
        for index, rule in enumerate(rules):
            on = set(rule.get("on", ()))
            inherit = stats and source == "condition" and rule["op"] == "disadvantage"
            triggers = keys | stats if inherit else keys
            if bool(on & AGAINST) != target or triggers.intersection(rule.get("exclude", ())):
                continue
            if on and not triggers.intersection(on):
                if not (target and "unknown" in keys and on & {"near", "far"}):
                    continue
                rule = dict(rule, when=render("state_near" if "near" in on else "state_far"))
            op = rule["op"]
            if inherit and any(k.startswith(("skill:", "spec:", "stat:")) for k in on & triggers):
                # A condition can list the skill and its characteristic separately.
                key = rule.get("origin"), rule.get("when")
                if key in applied:
                    continue
                applied.add(key)
            if op in DUE and (rule.get("once") or rule.get("stop")):
                from imbot.care import marker
                if marker(tx, character, "checked_"+source if rule.get("once") else "stopped", row):
                    if rule.get("stop"):
                        yield dict(op="manual", label=label, target=False, when=render("state_stopped"))
                    continue
            if op == "difficulty":
                rule = dict(rule, modifier=content().difficulties[rule["value"]])
            if op == "cap":
                value = sheet.derived(tx, character)["toughness"]
                if value == 0 and combatants.card(tx, character):
                    values = card_profiles.scores(tx, character)
                    value = bonus(values.get("stat:" + content().wound_scores["toughness"]))
                rule = dict(rule, value=value) if value is not None else dict(op="manual", when=render("state_blank"))
            note = dict(rule, label=label, target=target, ref=[source, row, index])
            note.pop("origin", None)
            yield note
        if until and not target:
            yield dict(op="duration", label=label, target=False, when=until)


def snapshot(call, subject, attack=None, answer=None):
    if not call.character or not (content().effects or content().care):
        return []
    tx, character = call.tx, call.character
    notes = list(matching(tx, character, match_keys(subject, attack, answer)))
    if content().care:
        for fact in sheet.wound_facts(tx, character)[3]:
            if fact.key in ("at_maximum", "over_maximum", "dying", "defeated"):
                notes.append(dict(op="manual", label=render("field_wounds"), when=sheet.fact_text(
                    fact.key, fact.new, fact.asked), target=False))
    if attack:
        distance = attack["situation"]["distance"]
        keys = {"against"}
        if attack["weapon"]["group"] == "melee":
            keys.update(("against_melee", "near"))
        elif distance:
            keys.add("near" if distance == content().armoury["ranges"][0] else "far")
        else:
            keys.add("unknown")
        notes.extend(matching(tx, attack["target"], keys, target=True))
        if any(n["op"] == "undefended" for n in notes):
            attack["undefended"] = True
        if any(n["op"] == "critical" for n in notes):
            attack["forced_critical"] = True
    return notes


def optional(note):
    return bool(note.get("when")) and note["op"] in ("advantage", "disadvantage", "limit", "difficulty", "fail")


def modified(inputs, notes, used):
    """Apply before cancellation, digit order and the difficulty calculation (pp. 186–189)."""
    changes = {}
    limits = {}
    for i, note in enumerate(notes):
        if optional(note) and i not in used:
            continue
        op = note["op"]
        if op in ("advantage", "disadvantage"):
            changes[op] = changes.get(op, getattr(inputs, op)) + 1
        elif op == "difficulty":
            name = note["value"]
            value = note["modifier"]
            if changes.get("difficulty", inputs.difficulty) > value:
                changes.update(difficulty_name=name, difficulty=value)
        elif op == "fail":
            limits["fail"] = True
        elif op in ("cap", "limit"):
            limits[op] = min(limits.get(op, note["value"]), note["value"])
    return replace(inputs, **changes), limits


def readable(tx, character, campaign, viewer, place):
    return place == "private" and (audience.sheet_access(tx, viewer.user, character, campaign) is not None
                                    or combatants.manager(tx, character, viewer.user) is not None)


def effect(note):
    op = note["op"]
    if op in ("manual", "note", "record"):
        return escape_markdown(note["when"])
    text = render("state_"+op, value=note.get("value", ""), amount=note.get("amount", ""),
                  name=note.get("name", ""), test=subject_label(note["test"]) if op == "check" else "")
    if op == "damage":
        text = render("state_die", sides=note["sides"]) if "sides" in note else render("state_damage", amount=note["amount"])
    if note.get("when"):
        text = render("state_when", when=escape_markdown(note["when"]), effect=text)
    return text


def line(note, allowed, used=False):
    source = escape_markdown(note["label"]) if allowed else render("state_hidden")
    if note["target"]:
        source = render("state_target", name=source)
    if not allowed and note["op"] in PRIVATE:
        text = render("state_target_private" if note["target"] else "state_private")
    elif not allowed and note["op"] == "cap":
        text = render("state_ceiling")
    elif not allowed and note["op"] == "gain":
        text = render("state_when", when=escape_markdown(note["when"]), effect=render("state_add"))
    else:
        text = effect(note)
    if optional(note) and not used:
        return render("state_optional", name=source, effect=text)
    return render("state_used" if used else "state_line", name=source, effect=text)


def question(call, notes, pending, subject, price):
    if not notes or call.confirmed:
        return pending
    automatic = any(n["op"] in ("fail", "blocked", "critical", "undefended") and not optional(n) for n in notes)
    if not pending and not automatic:
        return None
    need = pending.need if pending else Need(("effects",), "", {}, price, subject)
    lines = [line(n, not n["target"] or readable(call.tx, call.action.data["options"]["target"], call.campaign,
                                                 Viewer(call.actor), "private")) for n in notes]
    if automatic:
        lines.append(render("state_ask"))
    return Outcome("needs", need=replace(need, text="\n".join(filter(None, (need.text, *lines)))))


def selected(test):
    return {e.record["effect"] for e in test.history[1:] if "effect" in e.record}


def reminders(tx, test, viewer, place):
    first = test.history[0].record
    if not first.get("effects"):
        return
    used = selected(test)
    hidden = set()
    for i, note in enumerate(first.get("effects", ())):
        character = first["attack"]["target"] if note["target"] else test.character
        allowed = readable(tx, character, test.campaign, viewer, place)
        if not allowed and note["op"] in PRIVATE:
            if note["target"] in hidden:
                continue
            hidden.add(note["target"])
        yield test.id, f"effect_{i}", line(note, allowed, i in used)


def offers(test, reads, until):
    used = selected(test)
    for i, note in enumerate(test.history[0].record.get("effects", ())):
        if optional(note):
            label = render("state_offer", index=i+1, effect=render("state_"+note["op"], value=note.get("value", "")))
            yield Offer((), until, reads, f"effect_{i}", label, "roller",
                        unavailable=Msg("state_already") if i in used else None)
