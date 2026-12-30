"""Record wear and sign work under the ship action lock. SBT 35, 38–40."""
import json

from engine.table.outcomes import refuse
from engine.table.records import Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot import cards, rules, ship_moves, ships, upkeep


def expression(pool):
    return ships.expression(pool) + (f'+{pool["add"]}' if pool.get("add") else "")


def roll(call, pool):
    faces = call.dice(pool["dice"], pool["sides"])
    value = sum(faces) + pool.get("add", 0)
    return value, f"{expression(pool)} · {rules.dice_text(faces)} = {value}"


def start_text(skip):
    if not upkeep.installed():
        return render("ship_manual_start")
    if skip:
        return render("ship_skip")
    return render("ship_start_roll", dice=expression(upkeep.installed()["repairs"]["start"]))


def open_rows(call, row, source, count, lines, chosen=None):
    table = upkeep.installed()["issues"]
    n = row["character_id"]
    last, = call.tx.execute("SELECT coalesce(max(entry),0) FROM mosh_ship_repairs WHERE character_id=?", (n,)).fetchone()
    previous = upkeep.entries(call.tx, n)
    opened = []
    for entry in range(last+1, last+count+1):
        if chosen:
            face, spec = chosen
        else:
            face = call.dice(1, table["die"])[0] % table["die"]
            spec = upkeep.lookup(face)
        effects = []
        for change in spec.get("effects", ()):
            if change["code"] == "score" and "dice" in change:
                loss, text = roll(call, change)
                change = dict(change, amount=loss, roll=text)
            effects.append(change)
        repeat = next((p["entry"] for p in previous if p["face"] == face and
                       (face is not None or p["name"].casefold() == spec["name"].casefold())), None)
        item = dict(character_id=n, entry=entry, kind=spec["kind"], name=spec["name"], source=source,
                    face=face, effects=effects, effect=spec.get("effect", ""), repeat_of=repeat)
        lines.append(upkeep.describe(item, live=False))
        if note := upkeep.affected(call.tx, row, changes=effects):
            lines.append(note.strip())
        previous.append(item)
        opened.append(item)
    return opened


def save(call, event, opened):
    call.tx.executemany("INSERT INTO mosh_ship_repairs(character_id,entry,kind,name,source,face,effects,effect,"
                        "repeat_of,event_id) VALUES(:character_id,:entry,:kind,:name,:source,:face,:effects,"
                        ":effect,:repeat_of,:event_id)",
                        [dict(item, effects=json.dumps(item["effects"], ensure_ascii=False), event_id=event)
                         for item in opened])


def starting(call, row, lines):
    count, text = roll(call, upkeep.installed()["repairs"]["start"])
    lines.append(render("ship_condition", roll=text))
    return open_rows(call, row, "start", count, lines)


def inspect(call, row, reading, purpose):
    lines = [render("ship_inspect", purpose=upkeep.purpose(purpose), verdict=rules.verdict(reading))]
    opened = []
    if not reading["passed"]:
        counts = upkeep.installed()["repairs"][purpose]
        opened = open_rows(call, row, purpose, counts["critical" if reading["critical"] else "failure"], lines)
    if purpose == "after_battle" and call.tx.execute(
            "SELECT 1 FROM mosh_ship_hits WHERE character_id=? AND status='pending' LIMIT 1",
            (call.character,)).fetchone():
        lines.append(render("eco_late_hit"))
    event = ships.record(call, row, "inspection", "\n".join(lines), operation=purpose)
    save(call, event, opened)
    reading["inspection"] = lines
    if any(item["repeat_of"] for item in opened):
        reading["repeats"] = [item["entry"] for item in opened if item["repeat_of"]]


def targets(ship, role, covered=False):
    options = []
    if role == "warden":
        if any(not covered or item["kind"] == "major" for item in ship["issues"]):
            options.append("issue")
        if ship["hull"] < ship["max_hull"]:
            options.append("hull")
        if ship["mdmg"]:
            options.append("megadamage")
    elif role == "crew" and not covered and any(item["kind"] == "minor" for item in ship["issues"]):
        options.append("issue")
    return options


def selected(tx, n, entry):
    return tx.execute("SELECT * FROM mosh_ship_repairs WHERE character_id=? AND entry=?", (n, entry)).fetchone()


def choose(call, data):
    item = selected(call.tx, call.character, data.get("entry"))
    if not item:
        return refuse("ship_pick")
    if item["status"] != "open":
        return refuse("ship_settled", entry=item["entry"], status=item["status"])
    return item


def issue(call, row, data):
    operation = data["operation"]
    face, kind, name = data.get("face"), data.get("kind"), data.get("name")
    new = any(x is not None for x in (face, kind, name))
    if (operation != "add" and new or
            operation in ("start", "manual", "dismiss_report", "add") and data.get("entry") is not None):
        return refuse("ship_issue_args")
    lines = []
    if operation in ("start", "manual", "dismiss_report"):
        if operation == "dismiss_report":
            if not upkeep.due(call.tx, call.character):
                return refuse("ship_no_report")
        elif upkeep.started(call.tx, call.character):
            return refuse("ship_set_by_hand" if upkeep.marked(call.tx, call.character, "manual") else "ship_started")
        if operation != "start":
            text = render("ship_set_by_hand" if operation == "manual" else "ship_dismissed_report", ship=call.character)
            if not call.confirmed:
                if operation == "dismiss_report":
                    text = render("ship_waive", ship=call.character)
                return ship_moves.preview(row, text)
            ships.record(call, row, "issue", text, operation=operation)
            return Outcome("done")
        if not call.confirmed:
            return ship_moves.preview(row, start_text(False), upkeep=upkeep.installed())
        opened = starting(call, row, lines)
    elif operation == "add":
        if face is not None and not (name is not None or kind):
            spec = upkeep.lookup(face)
            if not spec:
                return refuse("ship_range", field="face", maximum=upkeep.installed()["issues"]["die"]-1)
        elif face is None and name and name.strip() and cards.valid_text(name, 48) and "@" not in name and kind:
            spec = dict(name=name.strip(), kind=kind)
        else:
            return refuse("ship_issue_args")
        if not call.confirmed:
            changes = [upkeep.preview_effect(e) for e in spec.get("effects", ())]
            text = render("ship_add_issue", kind=spec["kind"], name=escape(spec["name"]))
            return ship_moves.preview(row, "\n".join(filter(None, (text, spec.get("effect"), *changes))), spec=spec)
        opened = open_rows(call, row, "manual", 1, lines, (face, spec))
    else:
        item = choose(call, data)
        if isinstance(item, Outcome):
            return item
        if operation == "worsen" and item["kind"] != "minor":
            return refuse("ship_not_minor")
        if data.get("same") and not item["repeat_of"]:
            return refuse("ship_pick")
        action = "same" if data.get("same") else operation
        text = render("ship_issue_" + action, entry=item["entry"], name=escape(item["name"]), prior=item["repeat_of"])
        if not call.confirmed:
            return ship_moves.preview(row, text)
        if operation == "worsen":
            event = ships.record(call, row, "issue", text)
            call.tx.execute("UPDATE mosh_ship_repairs SET kind='major',worsened_by=? WHERE character_id=? AND entry=?",
                            (event, call.character, item["entry"]))
            return Outcome("done")
        return close(call, row, item, "struck", text)
    save(call, ships.record(call, row, "issue", "\n".join(lines)), opened)
    return Outcome("done")


def close(call, row, item, status, text, cost=""):
    text += upkeep.affected(call.tx, row, closing=True, changes=json.loads(item["effects"]))
    event = ships.record(call, row, "issue" if status == "struck" else "repair", text)
    call.tx.execute("UPDATE mosh_ship_repairs SET status=?,closed_by=?,cost=? WHERE character_id=? AND entry=?",
                    (status, event, cost, call.character, item["entry"]))
    return Outcome("done")


def tracker(total):
    item = ships.effect(total)
    code = item.get("code")
    if code == "navigation_offline":
        summary = item["name"] + " · " + render("ship_navigation_work")
    elif code == "life_support":
        summary = item["name"] + " · " + render("ship_life_work")
    else:
        summary = ships.effect_text(item)
    key = "ship_impact" if code == "hull_breach" else "ship_ongoing"
    return render("ship_rig", effect=render(key, summary=summary))


def repair(call, row, data):
    from moshbot import economy, fittings
    target, amount = data["target"], data.get("amount")
    item = None
    if target not in ("issue", "hull", "megadamage"):
        return refuse("ship_target_invalid")
    minor = False
    if target == "issue":
        if amount is not None:
            return refuse("ship_repair_args")
        item = choose(call, data)
        if isinstance(item, Outcome):
            return item
        minor = item["kind"] == "minor"
        text = render("ship_fix", kind=item["kind"], entry=item["entry"], name=escape(item["name"]))
        amount = 1
    else:
        if not amount or data.get("entry") is not None:
            return refuse("ship_repair_args")
        ship = upkeep.effective(call.tx, row)
        field = "mdmg" if target == "megadamage" else "hull"
        maximum = ship["mdmg"] if field == "mdmg" else ship["max_hull"] - ship["hull"]
        if not 1 <= amount <= maximum:
            return refuse("ship_points", field=target, maximum=maximum)
        value = ship[field] + (amount if field == "hull" else -amount)
        text = render("roll_change", field=target, old=ship[field], new=value)
        text += "\n" + tracker(value if field == "mdmg" else ship["mdmg"])
    pool = upkeep.installed()["repairs"]["minor_days" if minor else "major_cost"]
    if minor:
        text += "\n" + render("ship_minor_done" if call.confirmed else "ship_minor_work",
                              ship=call.character, entry=item["entry"])
    else:
        text += "\n" + render("ship_port")
    level = row["class"]
    if not call.confirmed:
        text = "\n".join([text, *fittings.notes(call.tx, call.character, "repair")])
    covered = data.get("covered")
    if covered:
        cost = render("eco_covered_repair")
    elif not minor and not level:
        cost = render("ship_unpriced")
    elif not call.confirmed:
        cost = render("ship_estimate_days" if minor else "ship_estimate_cost", dice=expression(pool),
                      count=amount, level=level)
    elif minor:
        cost = render("ship_days", roll=roll(call, pool)[1])
    else:
        rolls = [roll(call, pool) for _ in range(amount)]
        cost = render("ship_bill", rolls=" · ".join(s for _, s in rolls), level=level,
                      total=level * sum(n for n, _ in rolls))
    text += "\n" + cost
    if not minor and not covered:
        if not economy.installed():
            text += "\n" + render("ship_payer")
        elif level:
            text += " · " + economy.payer(call, "repairs")
    if not covered and (minor or level) and upkeep.other_dice(upkeep.effective(call.tx, row)):
        text += "\n" + render("ship_other_dice")
    if not call.confirmed:
        return ship_moves.preview(row, text, pool=pool)
    if item:
        return close(call, row, item, "fixed", text, cost)
    ship_moves.update(call, field, value)
    return text
