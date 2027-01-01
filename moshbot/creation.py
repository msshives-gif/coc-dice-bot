"""Creation projections and panels. Only Finish writes the playable sheet."""
from collections import Counter
import json

from engine.table import contracts as c
from engine.table.steps import Control, Panel, Step, Verdict, paused
from engine.table.ticks import Many
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot import gear
from moshbot.content import content
from moshbot.creation_content import allowed


ORDER = ("stats", "saves", "class", "health", "skills", "kit", "credits", "identity")


def draft(tx, n):
    row = tx.execute("SELECT d.answers,d.version,d.revision,c.revision,c.name,s.finished FROM mosh_drafts d "
                     "JOIN characters c USING(character_id) JOIN mosh_sheets s USING(character_id) "
                     "WHERE d.character_id=? AND d.manual=0", (n,)).fetchone()
    if row is None or row[5]:
        return None
    if not content().creation or row[1] != content().creation["version"] or row[2] != row[3]:
        return {}  # Never interpret saved choices against different starting tables.
    return dict(json.loads(row[0]), draft_name=row[4])


def rules():
    return content().creation


def career(a):
    return rules()["classes"].get(a.get("class"))


def skills(a):
    return career(a)["fixed"] + a["picks"]


def linked_names(code):
    return " / ".join(content().skills[k]["name"] for k in rules()["prerequisites"].get(code, ()))


def prerequisite(code, known):
    if rules() and not allowed(rules(), code, known):
        return render("build_requires", skill=content().skills[code]["name"],
                      skills=linked_names(code))
    return ""


def skill_flags(codes, known):
    from engine.table.exceptions_log import Flag
    return [Flag(render("build_warning", why=why), "skill", code)
            for code in codes if (why := prerequisite(code, known))]


def scores(a):
    result = {k: r["value"] for group in ("stats", "saves") for k, r in a.get(group, {}).items()}
    if row := career(a):
        for key, amount in row["adjust"].items():
            result[key] += amount
        if a.get("stat"):
            result[a["stat"]] += row["choice"]
    return result


def counts(picks):
    return Counter(rules()["tiers"].index(content().skills[k]["tier"]) for k in picks)


def route(a):
    taken = counts(a["picks"])
    matches = [i for i, path in enumerate(career(a)["routes"]) if Counter(path) == taken]
    return matches[0] if len(matches) == 1 else None


def choices(row):
    paths = []
    for path in row["routes"]:
        paths.append(" + ".join(f"{path.count(i)} {tier}" for i, tier in enumerate(rules()["tiers"]) if i in path))
    return render("build_route", paths=render("build_or").join(paths))


def kit(a):
    if a.get("kit") == "kit":
        return career(a)["loadouts"][a["loadout"]]


def gear_items(row):
    profiles = content().combat
    armour = row["armour"]
    suit = (dict(armour, dr=0) if isinstance(armour, dict) else profiles["armour"][armour])
    weapons = [profiles["weapons"][item["name"]] | item for item in row["weapons"]]
    return suit, weapons


def table_name(a, key):
    return rules()["patches" if key == "patch" else "trinkets"][a[key]]["name"]


def notes(a):
    parts = [render("build_notes", credits=a["credits"]["value"])]
    for key in ("trinket", "patch"):
        parts.append(render("build_" + key) + " · " + table_name(a, key))
    if row := kit(a):
        parts.append(row["note"])
    if pronouns := a.get("pronouns"):
        parts.append(render("build_pronouns") + " · " + pronouns)
    parts.append(a.get("notes", ""))
    return "\n".join(filter(None, parts))


def arithmetic(roll):
    dice = " + ".join(map(str, roll["faces"]))
    return f'({dice}) {roll["operation"]} = {roll["value"]}'


def readings(a, step):
    if step in ("stats", "saves"):
        for k, r in a[step].items():
            yield content().scores[k] + " · " + arithmetic(r)
    elif step in ("health", "credits"):
        yield render("field_health" if step == "health" else "build_credits") + " · " + arithmetic(a[step])
    elif step == "kit":
        if row := kit(a):
            suit, weapons = gear_items(row)
            items = [item["name"] for item in (suit, *weapons)] + [row["note"]]
            yield f'{a["class"]} {a["loadout"]:02} · ' + " · ".join(filter(None, items))
        for key in ("trinket", "patch"):
            yield f'{render("build_" + key)} {a[key]:02} · ' + table_name(a, key)


def history(tx, n):
    for raw, in tx.execute("SELECT lines FROM events WHERE character_id=? AND kind='creation' ORDER BY event_id", (n,)):
        for line in json.loads(raw):
            if line["key"] == "creation_roll":
                yield escape(line["new"])


def route_label(slots):
    return " + ".join(rules()["tiers"][i] for i in slots)


def adjustments(row):
    parts = [f'{content().scores[k]} {v:+}' for k, v in row["adjust"].items()]
    if row["choice"]:
        parts.append(render("build_bonus", amount=row["choice"]))
    return ", ".join(parts + [render("build_wounds", maximum=row["wounds"])])


def skill_names(a):
    return ", ".join(f'{content().skills[k]["name"]} +{content().skills[k]["bonus"]}' for k in skills(a))


def summary(a, step):
    row = career(a)
    if step in ("stats", "saves") and step in a:
        values = scores(a)
        return " · ".join(f"{content().scores[k]} {values[k]}" for k in a[step])
    if step == "class" and row:
        choice = f' · {content().stats[a["stat"]]} {row["choice"]:+}' if a.get("stat") else ""
        return a["class"] + choice + " · " + render("build_wounds", maximum=row["wounds"])
    if step == "health" and step in a:
        vitals = render("build_vitals", value=a["health"]["value"], floor=content().rules["minimum"])
        return vitals
    if step == "skills" and row:
        return "\n".join([skill_names(a), *(f.text for f in skill_flags(a["picks"], set(skills(a))))])
    if step == "kit" and step in a:
        if item := kit(a):
            suit, weapons = gear_items(item)
            return "\n".join(gear.describe(i) for i in (suit, *weapons))
        return render("build_shop")
    if step == "credits" and step in a:
        return arithmetic(a["credits"])
    if step == "identity" and "credits" in a:
        return escape(a.get("name", a["draft_name"])) + "\n" + escape(notes(a))
    return ""


def response(name):
    if name and name not in content().classes:
        return render("sheet_uninstalled", name=escape(name))
    row = content().classes.get(name, {})
    if not row.get("response"):
        return ""
    trigger, _, code = row["trigger"].partition(":")
    when = render("build_when_" + trigger, save=content().saves[code]) if code else render("build_when_" + trigger)
    return render("build_response", when=when, text=row["response"])


def need(a, step):
    if step == "class":
        if not career(a):
            return render("build_choose")
        if career(a)["choice"] and not a.get("stat"):
            return render("build_bonus", amount=career(a)["choice"])
    elif step == "skills":
        if not career(a):
            return render("build_skills")
        if route(a) is None:
            return choices(career(a))
    elif step == "identity":
        if "name" not in a:
            return render("build_personal")
        if "kit" in a and len(notes(a)) > 400:
            return render("build_shorten")
    elif step == "kit":
        if step not in a and "trinket" in a:
            return render("build_draw")
        if step not in a:
            return render("build_draw") + " / " + render("build_cash")
    elif step not in a:
        return roll_label(step)
    return ""


def roll_label(step):
    return render("build_roll", label=render("field_health" if step == "health" else "build_" + step))


def order(a):
    if a is None:
        return ()
    if not a:
        return (Step("paused", render("build_paused"), "", (render("build_changed"),)),)
    result = []
    available = True
    for key in ORDER:
        pending = need(a, key)
        result.append(Step(key, render("build_" + key), summary(a, key), (pending,) if pending else (), available))
        available = available and not pending
    return tuple(result)


def creation_steps(tx, character):
    return order(draft(tx, character))


def panel(controls, *lines, finish=None):
    return Panel(tuple(controls), c.Page("", (), tuple(lines), "", ()), finish=finish)


def class_panel(a):
    if row := career(a):
        controls = []
        lines = [adjustments(row), response(a["class"])]
        if row["choice"]:
            lines.append(render("build_adjust"))
            controls.extend(Control("stat_" + k, f'{name} {row["choice"]:+}', disabled=a.get("stat") == k)
                            for k, name in content().stats.items())
        controls.append(Control("reset", render("build_change"), confirm=True, kind="discard"))
        return panel(controls, *lines)
    options = []
    for name, row in rules()["classes"].items():
        fixed = [content().skills[k]["name"] for k in row["fixed"]]
        options.append(f"**{name}** · {adjustments(row)}\n" + " · ".join(fixed + [
            " / ".join(map(route_label, row["routes"])), response(name)]))
    return panel([Control("class", render("build_choose"), choices=tuple(c.Entry(k, k, "") for k in rules()["classes"]))],
                 *options)


def skill_panel(a):
    row = career(a)
    controls, hints = [], []
    for i, tier in enumerate(rules()["tiers"]):
        most = max(path.count(i) for path in row["routes"])
        if not most:
            continue
        options = []
        for code in rules()["by_tier"][i]:
            if code in row["fixed"]:
                continue
            skill = content().skills[code]
            links = linked_names(code)
            if len(links) > limits.OPTION_TEXT:
                hints.append(prerequisite(code, set()))
            options.append(c.Entry(code, f'{skill["name"]} +{skill["bonus"]}', links))
        saved = tuple(k for k in a["picks"] if k in rules()["by_tier"][i])
        controls.append(Control(str(i), tier, choices=tuple(options), many=Many(most, ticked=saved)))
    fixed = ", ".join(content().skills[k]["name"] for k in row["fixed"])
    return panel(controls, fixed, *hints)


def selected(selections):
    # The stored list stays readable for old drafts. Its order no longer selects a slot.
    return [code for tier in sorted(selections) for code in selections[tier]]


def step_ticks(tx, character, step, selections):
    a = draft(tx, character)
    a["picks"] = selected(selections)
    lines = [flag.text for flag in skill_flags(a["picks"], set(skills(a)))]
    if route(a) is not None:
        return Verdict(tuple(lines))
    row = career(a)
    taken = counts(a["picks"])
    # A tier's menu limit can come from a different route. Count only paths still reachable by adding ticks.
    remaining = {len(path) - len(a["picks"]) for path in row["routes"] if taken <= Counter(path)}
    lines.insert(0, choices(row))
    return Verdict(tuple(lines), remaining=render("build_or").join(map(str, sorted(remaining))))


def step_view(tx, character, key, detail):
    a = draft(tx, character)
    return view(a, key, detail, history(tx, character) if a == {} else ())


def view(a, key, detail="", archive=()):
    if detail or a is None:
        return panel([])
    if not a:
        return paused(Control("manual", render("build_manual"), confirm=True, kind="discard"),
                      render("build_restart"), render("build_transfer"), *archive, installed=bool(rules()))
    if key == "review":
        finish = Control("finish", render("sheets_finish"), disabled=any(s.missing for s in order(a)))
        return panel([], response(a["class"]) if career(a) else "", render("build_final"), finish=finish)
    if key == "class":
        return class_panel(a)
    if key == "skills":
        return skill_panel(a)
    if key == "identity":
        room = 400 - len(notes(dict(a, pronouns="x" * 32, notes=""))) - 1
        room = max(room, len(a.get("notes", "")))
        fields = (c.FormField("name", "", required=True, maximum=70, caption=render("field_name"),
                              initial=a.get("name", a["draft_name"])),
                  c.FormField("pronouns", "", maximum=32, caption=render("build_pronouns"), initial=a.get("pronouns")),
                  c.FormField("notes", "", maximum=room, paragraph=True, caption=render("field_notes"), initial=a.get("notes")))
        feedback = (render("build_shorten"),) if len(notes(a)) > 400 else ()
        return panel([Control("profile", render("build_personal"), fields, kind="step")], *feedback)
    if key == "kit":
        pools = rules()["credits"]
        if key not in a and "trinket" in a:
            return panel([Control("kit", render("build_draw"))], render("build_again"))
        if key not in a:
            return panel([Control("kit", render("build_draw")), Control("cash", render("build_cash"))],
                         render("build_equipment", kit=pools["kit"], cash=pools["cash"]), render("build_final_roll"))
        return panel([], *map(escape, readings(a, key)), render("build_loose"))
    pool = rules()[key]
    label = roll_label(key)
    if key in a:
        rolls = () if key == "credits" else readings(a, key)
        return panel([Control("roll", label, disabled=True)], *map(escape, rolls))
    formula = (f'{pool["dice"]}d{pool["sides"]} × {pool[a["kit"]]}' if key == "credits" else
               render("build_pool", count=pool["dice"], sides=pool["sides"], add=pool["add"]))
    note = render("build_shop") if key == "credits" and a["kit"] == "cash" else ""
    return panel([Control("roll", label, kind="step")], note, formula, render("build_final_roll"))
