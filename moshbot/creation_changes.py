"""One guarded step per journal transaction. Keep the original dice through every choice."""
import json

from engine.table.exceptions_log import Flag, record_flags, warning
from engine.table.changes import valid_name
from engine.table.contracts import revise
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.steps import checked_step, roll_receipt, saved_answers
from engine.text.i18n import render
from engine.text.post_text import escape_typed

from moshbot import creation as flow, gear, sheet
from moshbot.content import content


def begin(call):
    call.tx.execute("INSERT INTO mosh_drafts(character_id,revision,version,answers) "
                    "SELECT character_id,revision,?,? FROM characters WHERE character_id=?",
                    (flow.rules()["version"], json.dumps({"picks": []}), call.character))


def roll(call, pool, method=None):
    faces = call.dice(pool["dice"], pool["sides"])
    value = sum(faces) * pool[method] if method else sum(faces) + pool["add"]
    operation = f"× {pool[method]}" if method else f'+ {pool["add"]}'
    return dict(faces=faces, operation=operation, value=value)


def record(call, a, step, key, choice, fields):
    data = flow.rules()
    if step in ("stats", "saves"):
        a[step] = {k: roll(call, data[step]) for k in getattr(content(), step)}
    elif step in ("health", "credits"):
        a[step] = roll(call, data[step], a.get("kit") if step == "credits" else None)
    elif key == "reset":
        if flow.kit(a):
            a.setdefault("loadouts", {})[a["class"]] = a["loadout"]
            a["previous_class"] = a["class"]
            del a["kit"], a["loadout"]
        for k in ("class", "stat", "route"):
            a.pop(k, None)
        a["picks"] = []
    elif key == "class":
        a["class"] = choice
        if choice in a.get("loadouts", {}):
            a.update(kit="kit", loadout=a["loadouts"][choice])
    elif key.startswith("stat_"):
        a["stat"] = key[5:]
    elif key == "take":
        a["picks"] = flow.selected(fields)
        a.pop("route", None)
        if (route := flow.route(a)) is not None:
            a["route"] = route
    elif step == "kit":
        a["kit"] = key
        if key == "kit":
            a["loadout"] = call.dice(1, 10)[0] % 10
        for k in ("trinket", "patch"):
            if k not in a:
                a[k] = call.dice(1, 100)[0] % 100
    elif key == "profile":
        if not valid_name(fields["name"]) or not fields["pronouns"].isprintable():
            return refuse("sheet_invalid")
        a.update(fields)
        if len(flow.notes(a)) > 400:
            return refuse("build_shorten")
    else:
        return refuse("build_invalid")


def finish(call, a, save):
    tx, n = call.tx, call.character
    row = sheet.sheet(tx, n)
    health = a["health"]["value"]
    row.update(name=a["name"], career=a["class"], notes=flow.notes(a), health=health,
               max_health=health, wounds=0, max_wounds=flow.career(a)["wounds"])
    numbers = flow.scores(a)
    save(tx, n, row, numbers)
    tx.execute("INSERT INTO mosh_origins(character_id,method) VALUES(?,'guided') "
               "ON CONFLICT(character_id) DO UPDATE SET method='guided'", (n,))
    from moshbot import accounts
    values = accounts.account(tx, n)
    opening = accounts.cash(values, a["credits"]["value"], render("dock_open"))
    accounts.store(tx, n, values)
    lines = [Line("name", a["draft_name"], row["name"]), Line("finished", 0, 1), opening]
    tx.executemany("INSERT INTO mosh_skills(character_id,code) VALUES(?,?)", [(n, k) for k in flow.skills(a)])
    if item := flow.kit(a):
        suit, weapons = flow.gear_items(item)
        gear.store(tx, n, dict(armour=suit["name"], ap=suit["ap"], dr=suit["dr"],
                               special=suit.get("special", ""), bleeding=0, pending=""))
        lines.append(Line("gear", None, gear.describe(suit)))
        for weapon in weapons:
            gear.add(tx, n, weapon)
            lines.append(Line("gear", None, gear.describe(weapon)))
    tx.execute("UPDATE mosh_sheets SET finished=1 WHERE character_id=?", (n,))
    tx.execute("DELETE FROM mosh_drafts WHERE character_id=?", (n,))
    lines.extend(Line(k, None, row[k]) for k in ("career", "health", "max_health", "wounds", "max_wounds", "notes"))
    lines.extend(Line("score:" + k, None, value) for k, value in numbers.items())
    lines.extend(Line("skill", None, code) for code in flow.skills(a))
    call.journal.event("finish", n, lines=tuple(lines))
    return sheet_done(n)


def make(call, change, a, save):
    step, key = change.data.get("step"), change.data.get("control")
    choice = change.data.get("choice", "")
    if a is None or (step != "review" and
            not any(s.key == step and s.available for s in flow.order(a))):
        return refuse("build_invalid")
    tx, n = call.tx, call.character
    panel = flow.view(a, step, change.data.get("detail", ""))
    fields, issue = checked_step(tx, panel, change, "build_invalid", bad_fields="sheet_invalid")
    if issue:
        return issue
    if key in ("manual", "restart"):
        raw, = tx.execute("SELECT answers FROM mosh_drafts WHERE character_id=?", (n,)).fetchone()
        text = render("build_restart_loss" if key == "restart" else "build_switch_question")
        lost = render("build_saved", items=escape_typed(saved_answers(raw, omit=("draft_name",))))
        if issue := warning(call, loss=text+"\n"+lost, reason="discard", stamp=(flow.rules() or {}).get("version")):
            return issue
    if key == "restart":
        tx.execute("DELETE FROM mosh_drafts WHERE character_id=?", (n,))
        revise(tx, n)
        begin(call)
        call.journal.event("creation", n, lines=(Line("creation", "paused", key),))
        return sheet_done(n)
    if key == "manual":
        tx.execute("UPDATE mosh_drafts SET manual=1 WHERE character_id=?", (n,))
        tx.execute("INSERT OR IGNORE INTO mosh_origins(character_id,method) VALUES(?,'typed')", (n,))
        revise(tx, n)
        call.journal.event("creation", n, lines=(Line("creation", "paused", "manual"),))
        return sheet_done(n)
    if key == "finish":
        return finish(call, a, save)
    if key == "reset":
        items = [flow.summary(a, "class"), flow.skill_names(a)]
        lost = render("build_drop_class", items=escape_typed(" · ".join(filter(None, items))))
        if flow.kit(a):
            lost += "\n" + render("build_drop_kit", items=escape_typed(next(flow.readings(a, "kit"))))
        if issue := warning(call, loss=lost, reason="discard", stamp=flow.rules()["version"]):
            return issue
    flags = []
    if key == "take":
        picks = flow.selected(fields)
        known = set(flow.career(a)["fixed"] + picks)
        previous = flow.skill_flags(a["picks"], set(flow.skills(a)))
        flags = [flag for flag in flow.skill_flags(picks, known) if flag not in previous]
        choice = json.dumps(fields)
        if issue := warning(call, flags, stamp=flow.rules()["version"],
                            changes=(Line("creation", step, key, choice),)):
            return issue
    replacing = step == "kit" and "trinket" in a
    if why := record(call, a, step, key, choice, fields):
        return why
    if flow.kit(a) and (previous := a.pop("previous_class", None)) and previous != a["class"]:
        note = render("build_rerolled", old=previous, new=a["class"])
        record_flags(call, [Flag(note, "loadout", a["class"])])
    name = a.pop("draft_name")
    revise(tx, n)
    tx.execute("UPDATE mosh_drafts SET revision=revision+1, answers=? WHERE character_id=?", (json.dumps(a), n))
    lines = [Line("creation", step, key, choice)]
    rolls = list(flow.readings(a, step))
    if replacing:
        rolls = rolls[:1]
    if rolls:
        lines.append(Line("draft_name", None, name))
        lines.extend(Line("creation_roll", None, line) for line in rolls)
    if not flags:  # A confirmed exception already carries this change.
        call.journal.event("creation", n, lines=tuple(lines))
    return sheet_done(n)


def receipts(tx, events):
    for event in events:
        row = tx.execute("SELECT character_id,lines FROM events WHERE event_id=? AND kind='creation'", (event,)).fetchone()
        if row:
            lines = json.loads(row[1])
            name = next((line["new"] for line in lines if line["key"] == "draft_name"), "")
            yield from roll_receipt(lines, render("build_public", sheet=row[0], name=escape_typed(name)), escape_typed)
