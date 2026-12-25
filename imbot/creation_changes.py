"""Apply one creation input under the journal lock. A refusal rolls back the entire grant."""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
import re

from engine.table.journal import Line
from engine.table.records import Outcome
from engine.text.i18n import Msg
from engine.text.post_text import escape_markdown
from imbot import creation as flow, creation_content, experience, gear_changes, gear_forms, payments
from imbot import talent_changes, talents
from imbot.content import content
from imbot.talent_content import valid_topic


def _refuse(key, **data):
    return Outcome("refused", Msg(key, **data))


def _roll(call, step, label, count, sides, result, chart=""):
    faces = call.dice(count, sides)
    answer = result(sum(faces))
    _record(call, step, label, " + ".join(map(str, faces)), answer, chart)
    return answer


def _record(call, step, label, dice, answer, chart=""):
    index, = call.tx.execute("SELECT coalesce(max(ordinal),0)+1 FROM im_creation_rolls WHERE character_id=?",
                             (call.character,)).fetchone()
    call.tx.execute("INSERT INTO im_creation_rolls VALUES(?,?,?,?,?,?,?)",
                    (call.character, index, step, label, dice, answer, chart))


def _part(call, step, short, amount):
    # Starting increases are separate from purchases, including after handoff (core pp. 50, 90).
    call.tx.execute("INSERT INTO im_parts VALUES(?,?,?,?)", (call.character, step, short, amount))
    call.tx.execute("INSERT INTO im_characteristics VALUES(?,?,?) ON CONFLICT(character_id,short_name) "
                    "DO UPDATE SET score=score+excluded.score", (call.character, short, amount))


def _scores(call, key, fields):
    """Core p. 50. The first throw alone qualifies for either premium."""
    tx, n = call.tx, call.character
    r = flow.rules()
    stats = content().characteristics
    previous = flow.last_scores(tx, n)
    if key == "roll":
        for short in stats:
            _roll(call, "scores", short, r["dice"], r["sides"], lambda total: total+r["base"])
        return
    if key == "keep":
        values = previous
    else:
        text = fields.get("numbers", "")
        if not re.fullmatch(r"[0-9]{1,3}(?:[ ,]+[0-9]{1,3})*", text):
            return _refuse("build_numbers")
        values = list(map(int, re.split(r"[ ,]+", text)))
    if len(values) != len(stats):
        return _refuse("build_numbers")
    if key == "buy":
        if sum(values) != r["pool"] or min(values) < r["minimum"] or max(values) > r["maximum"]:
            return _refuse("build_pool", pool=r["pool"], low=r["minimum"], high=r["maximum"])
        values = [v+r["base"] for v in values]
    elif sorted(values) != sorted(previous):
        return _refuse("build_arrange")
    if len(flow.dice(tx, n, "scores")) > len(stats) and key != "buy":
        key = "reroll"
    tx.execute("INSERT INTO im_steps(character_id,step,method,xp,complete) VALUES(?,?,?,?,1)",
               (n, "scores", key, r.get(key, 0)))
    for short, amount in zip(stats, values):
        _part(call, "scores", short, amount)


def _select(call, step, key, choice):
    """Core pp. 51–55, 74, Guide pp. 39–40, 46. A patron's decision has no roll table."""
    r = flow.rules()
    table = content().creation[step+"s"]
    method, xp = "chosen", 0
    if key.startswith("roll_"):
        column = key[5:]
        if step == "faction" and column == "core":
            column = flow.records(call.tx, call.character)["origin"]["choice"]
        rows = flow.origin_options(column) if step == "origin" else content().creation["faction_rolls"][column]
        attr = "id" if step == "origin" else "faction"
        choice = _roll(call, step, "Roll "+step, 1, r["roll"],
                       lambda face: next(v[attr] for v in rows if v["max"] >= face), column)
        method, xp = "rolled", r[step]
    if key == "reuse":
        choice = flow.prior(call.tx, call.character, step)["result"]
        method, xp = "rolled", r[step]
    if key == "patron":
        method, xp = "patron", r["patron"]
    if blocked := table[choice].get("excludes"):
        if any(t["entry"] == blocked for t in talents.rows(call.tx, call.character)):
            return _refuse("build_excluded", name=table[choice]["name"])
    call.tx.execute("INSERT INTO im_steps(character_id,step,method,choice,xp) VALUES(?,?,?,?,?)",
                    (call.character, step, method+("?" if step == "faction" else ""), choice, xp))


def _store(call, step, selected):
    for i, p in enumerate(selected):
        call.tx.execute("INSERT INTO im_picks VALUES(?,?,?,?,?,?,?) ON CONFLICT(character_id,step,slot) "
                        "DO UPDATE SET option=excluded.option,subject=excluded.subject",
                        (call.character, step, i, p["kind"], p["value"], p["option"], p["subject"]))


def _take(call, key, option, subject, step):
    """Reuse the grant's faces, rechecking the results against today's sheet. Post only new throws."""
    track = "talent_"+key
    previous = flow.dice(call.tx, call.character, track)
    faces = []

    def draw(count, sides):
        if len(faces) < len(previous):
            face = int(previous[len(faces)]["dice"])
        else:
            face, = call.dice(count, sides)
        faces.append(face)
        return [face]

    def remember(lines):
        for face, line in zip(faces[len(previous):], lines[len(previous):]):
            _record(call, track, flow.label("talent", key), str(face), line.partition(" → ")[2])

    return talent_changes.take(replace(call, dice=draw), key, option=option, subject=subject,
                               source=step, record_draws=remember)


def _talent(call, p, step, reminders):
    if not creation_content.valid_details(call.tx, content(), call.character, p["value"], p["option"], p["subject"]):
        return _refuse("build_details")
    for key, option, subject in flow.taking(call.tx, call.character, p):
        outcome = _take(call, key, option, subject, step)
        if outcome.status != "done":
            if getattr(outcome.why, "code", "") == "talent_repeat_gm":
                reminders.append(flow.repeat_note(key))
                continue
            return outcome


# Guide pp. 42–43. A listed skill bonus counts toward the creation limit.
SKILL_ADVANCE = 1


def _training(call, changes):
    """Core pp. 48, 74 and Guide pp. 42–43. Count the whole grant, including earlier steps."""
    sheet = talents.Sheet.read(call.tx, call.character)
    skills = Counter()
    specs = Counter()
    topics = {}
    for p in changes:
        if p["kind"] == "skill":
            skills[p["value"]] += SKILL_ADVANCE
        if p["kind"] == "spec":
            topic = topics.setdefault(p["subject"].casefold(), p["subject"])
            specs[(*p["value"].split(":"), topic)] += 1
    for name, count in skills.items():
        amount = count+sheet.skills.get(name, 0)
        if amount > flow.rules()["skill_cap"]:
            return _refuse("build_cap", name=name, limit=flow.rules()["skill_cap"])
        call.tx.execute("INSERT INTO im_skills VALUES(?,?,?) ON CONFLICT(character_id,name) "
                        "DO UPDATE SET advances=excluded.advances", (call.character, name, amount))
    for (skill, name, topic), count in specs.items():
        earlier = next(((s, a) for (k, v, s), a in sheet.special.items()
                        if (k, v, s.casefold()) == (skill, name, topic.casefold())), (topic, 0))
        topic, before = earlier
        if before+count > flow.rules()["spec_cap"]:
            return _refuse("build_cap", name=skill+" · "+name, limit=flow.rules()["spec_cap"])
        call.tx.execute("INSERT INTO im_specialisations(character_id,skill,name,subject,advances) VALUES(?,?,?,?,?) "
                        "ON CONFLICT(character_id,skill,name,subject) DO UPDATE SET advances=excluded.advances",
                        (call.character, skill, name, topic, before+count))


def _apply(call, row, selected):
    tx, n, step = call.tx, call.character, row["step"]
    if not flow.authorized(tx, n, row, selected):
        return _refuse("build_access")
    if issue := _training(call, selected):
        return issue
    data = flow.package(row)
    for p in selected:
        kind, value = p["kind"], p["value"]
        if kind == "stat":
            _part(call, step, value, flow.rules()["increase"])
        if kind in ("kit", "item"):
            note = "Starting kit · "+step+(" · "+p["subject"] if p["subject"] else "")
            for item in value.split(" + ") if kind == "kit" else [value]:
                try:
                    gear_forms.PARSE["g_name"][1](item, "g_name")
                except gear_forms.FormError as exc:
                    return _refuse(exc.code)
                tx.execute("INSERT INTO im_gear(character_id,name,note) VALUES (?,?,?)", (n, item, note))
    reminders = []
    for p in selected:
        if p["kind"] == "talent" and (issue := _talent(call, p, step, reminders)):
            return issue
    if step == "faction":
        amount = data["solars"]
        if isinstance(amount, list):
            earlier = [r for r in flow.dice(tx, n, step) if r["label"] == "Solars"]
            amount = int(earlier[0]["result"]) if earlier else _roll(call, step, "Solars", *amount, sum_value)
        tx.execute("UPDATE im_sheets SET solars=? WHERE character_id=?", (amount, n))
        origin = flow.package(flow.records(tx, n)["origin"])
        influence = next((p["value"] for p in selected if p["kind"] == "influence"), data["influence"])
        contact = next((p["subject"] for p in selected if p["kind"] == "contact"), "")
        level = 0 if origin.get("suppress") else data["level"]  # Guide p. 44
        tx.execute("UPDATE im_steps SET influence=?,level=?,contact=? WHERE character_id=? AND step=?",
                   (influence, level, contact, n, step))
    tx.execute("UPDATE im_steps SET complete=1,reminders=? WHERE character_id=? AND step=?",
               ("\n".join(reminders), n, step))
    if step == "origin":
        faction = flow.records(tx, n).get("faction")
        if faction and faction["complete"]:
            level = 0 if data.get("suppress") else flow.package(faction)["level"]
            tx.execute("UPDATE im_steps SET level=? WHERE character_id=? AND step='faction'", (level, n))
    gear_changes.settle(call)


def sum_value(total):
    return total


def _grant(call, row, key, choice, fields):
    tx, n, step = call.tx, call.character, row["step"]
    if key == "duty":
        tx.execute("UPDATE im_steps SET duty=?,method=rtrim(method,'?') WHERE character_id=? AND step=?",
                   ("" if choice == "box" else choice, n, step))
        return
    selected, _, _ = flow.progress(tx, n, row)
    if key == "details":
        p = selected[-1]
        p.update(fields)
        if p["kind"] == "spec" and not valid_topic(p["subject"]):
            return _refuse("build_topic")
        if p["kind"] == "spec" and not flow.authorized(tx, n, row, selected):
            return _refuse("build_access")
        if p["kind"] == "talent":
            for name, option, subject in flow.taking(tx, n, p):
                test = talents.prepare(talents.Sheet.read(tx, n), name, option, subject, step)
                if isinstance(test, str) and test != "talent_repeat_gm":
                    return _refuse("build_details")
                if option and test != "talent_repeat_gm" and p["option"]:
                    p["option"] = test["option"]
    elif key != "apply":
        if key in ("kit", "talent", "stat"):
            slots = list(flow.grants(tx, n, row, selected))
            if any(s.values == slots[len(selected)].values and p["value"] == choice for s, p in zip(slots, selected)):
                return _refuse("build_repeat")
        selected.append(dict(kind=key, value=choice,
                             option="", subject=""))
    _store(call, step, selected)
    if key == "apply":
        return _apply(call, row, selected)


def _subtract(tx, n, step):
    """Remove only this step's contribution, preserving unrelated rows and their identities."""
    for short, amount in tx.execute("SELECT short_name,amount FROM im_parts WHERE character_id=? AND step=?",
                                    (n, step)).fetchall():
        tx.execute("DELETE FROM im_characteristics WHERE character_id=? AND short_name=? AND score=?",
                   (n, short, amount))
        tx.execute("UPDATE im_characteristics SET score=score-? WHERE character_id=? AND short_name=?",
                   (amount, n, short))
    for p in flow.picks(tx, n, step):
        if p["kind"] == "skill":
            tx.execute("UPDATE im_skills SET advances=advances-? WHERE character_id=? AND name=?",
                       (SKILL_ADVANCE, n, p["value"]))
        elif p["kind"] == "spec":
            skill, name = p["value"].split(":")
            match = next(key for key, subject in tx.execute(
                "SELECT specialisation_id,subject FROM im_specialisations WHERE character_id=? AND skill=? AND name=?",
                (n, skill, name)) if subject.casefold() == p["subject"].casefold())
            tx.execute("UPDATE im_specialisations SET advances=advances-1 WHERE specialisation_id=?", (match,))
    for table in ("im_skills", "im_specialisations"):
        tx.execute(f"DELETE FROM {table} WHERE character_id=? AND advances=0", (n,))


def _redo(call, row, *, keep):
    """C6. Drop one package only. Reset picks keeps its method and award. Never delete dice."""
    tx, n, step = call.tx, call.character, row["step"]
    if row["complete"]:
        _subtract(tx, n, step)
        tx.execute("DELETE FROM im_talents WHERE character_id=? AND source=?", (n, step))
        if tx.execute("SELECT 1 FROM im_talents WHERE character_id=? GROUP BY entry HAVING max(taking)<>count(*)",
                      (n,)).fetchone():
            return _refuse("build_conflict")
        prefix = "Starting kit · "+step
        tx.execute("DELETE FROM im_gear WHERE character_id=? AND (note=? OR note LIKE ?)",
                   (n, prefix, prefix+" · %"))
        total = content().starting_fate + sum(talents.effects(t).get("fate", 0) for t in talents.rows(tx, n))
        tx.execute("UPDATE im_sheets SET fate_now=max(0,?-fate_total+fate_now),fate_total=? WHERE character_id=?",
                   (total, total, n))
        if step == "faction":
            tx.execute("UPDATE im_sheets SET solars=0 WHERE character_id=?", (n,))
    tx.execute("DELETE FROM im_steps WHERE character_id=? AND step=?", (n, step))
    if keep:
        method = row["method"].rstrip("?")+("?" if step == "faction" else "")
        tx.execute("INSERT INTO im_steps(character_id,step,method,choice,xp) VALUES(?,?,?,?,?)",
                   (n, step, method, row["choice"], row["xp"]))
    gear_changes.settle(call)


def stamp(tx, n):
    """An older writer cannot advance this witness when editing a draft."""
    tx.execute("UPDATE im_creation SET guided_revision=(SELECT revision FROM characters WHERE character_id=?) "
               "WHERE character_id=?", (n, n))


def after_role(call):
    """The continuation point. Credit the agreed creation award once (core p. 90)."""
    reminders = []
    for key, note in flow.bonuses(call.tx, call.character):
        if not key:
            reminders.append(note)
        elif (outcome := talent_changes.take(call, key, source="random", creation_draw=True)).status != "done":
            return outcome
    total = sum(v["xp"] for v in flow.records(call.tx, call.character).values())
    call.tx.execute("UPDATE im_creation SET handed=1,reminders=? WHERE character_id=?",
                    ("\n".join(reminders), call.character))
    if total:
        experience.record(call, experience.Move("", "", total, note="Guided creation"))


def _random(call):
    """Core p. 74. Keep the faces across revisions. Resolve against the final grants only."""
    pending = 1

    def result(value):
        nonlocal pending
        choices = flow.random_choices(value)
        pending += -1 if choices else 1
        return " / ".join(flow.label("talent", k) for k in choices) or "Draw twice"

    for _ in range(100):
        if not pending:
            return
        _roll(call, "bonus", "Random talent", 1, 100, result)
    if pending:
        call.tx.execute("UPDATE im_creation_rolls SET result=result||? WHERE character_id=? AND ordinal="
                        "(SELECT max(ordinal) FROM im_creation_rolls WHERE character_id=?)",
                        (f" · Ask the GM to resolve {pending} remaining draws.", call.character, call.character))


def make(call, change):
    tx, n = call.tx, call.character
    step, key = change.data.get("step"), change.data.get("control")
    choice = change.data.get("choice", "")
    detail = change.data.get("detail", "")
    order = flow.creation_steps(tx, n)
    if not order and (problem := flow.draft_problem(tx, n)):
        return Outcome("refused", flow.stopped(tx, n, problem))
    if not order or step != "review" and not any(s.available and s.key == step for s in order):
        return _refuse("build_input")
    panel = flow.step_view(tx, n, step, detail)
    control = next((a for a in panel.controls if a.key == key and not a.disabled and a.detail is None), None)
    if not control or choice not in ([e.key for e in control.choices] or [""]):
        return _refuse("build_input")
    fields = {e.key: e.value for e in change.fields}
    if (len(fields) != len(change.fields) or fields.keys() != {f.key for f in control.fields} or any(
            not isinstance(fields[f.key], str) or not fields[f.key].strip() or not fields[f.key].isprintable()
            or len(fields[f.key]) > f.maximum for f in control.fields)):
        return _refuse("build_input")
    first = len(flow.dice(tx, n))
    row = flow.records(tx, n).get(step)
    if key in ("redo", "clear"):
        issue = _redo(call, row, keep=key == "clear")
    elif step == "scores":
        issue = _scores(call, key, fields)
    elif step == "review":
        issue = after_role(call) if key == "continue" else _random(call)
    elif row:
        issue = _grant(call, row, key, choice, fields)
    else:
        issue = _select(call, step, key, choice)
    if issue:
        return issue
    # A changed taking can invalidate another step's saved option even before it grants a row.
    if key in ("redo", "clear", "apply") and creation_content.stored_problem(tx, content(), n):
        return _refuse("build_conflict")
    lines = [Line("creation", step, key, choice)]
    lines.extend(Line("creation_roll", None, flow.show_roll(r)) for r in flow.dice(tx, n)[first:])
    payments.revise(tx, n)
    stamp(tx, n)
    call.journal.event("creation", n, lines=tuple(lines))
    return Outcome("done", redraw=(f"sheet:{n}",))


def tell(tx, n, changes, public):
    rolls = [escape_markdown(line["new"]) for line in changes if line["key"] == "creation_roll"]
    if rolls:
        row = tx.execute("SELECT name FROM characters WHERE character_id=?", (n,)).fetchone()
        name = escape_markdown(row[0]) if row else "Character"
        return [f"{name} · creation · /sheet #{n}", *rolls]
    return [] if public else ["Saved · /sheet"]
