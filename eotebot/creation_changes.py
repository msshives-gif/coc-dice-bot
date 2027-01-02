"""Recheck each control and apply the complete foundation under the journal lock."""
from dataclasses import replace
import json

from engine.storage import builds
from engine.table.contracts import revise
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.changes import counter_edit, InvalidEdit
from engine.table.contracts import Bounds, Edit
from engine.table.exceptions_log import Flag, warning
from engine.table.records import Need, Outcome
from engine.table.steps import checked_step, roll_receipt, saved_answers
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed as escape

from eotebot import creation as flow, creation_later as later, foundation as f, motivation, sheet
from eotebot.content import content
from eotebot.dice import digest


def begin(call):
    call.tx.execute("INSERT INTO eote_creation(character_id,revision,version,answers) "
                    "SELECT character_id,revision,?,? FROM characters WHERE character_id=?",
                    (content().creation["digest"], json.dumps({"types": []}), call.character))


def retirement_work(tx, n, owner, now, deleting):
    """Close pending guided decisions, including purchases on the shared card."""
    from engine.table.housekeeping import Closure

    steps = {"apply": "build_apply", "undo": "build_reset", "typed": "build_typed", "finish": "sheets_finish"}
    sections = {"skills": "sheet_skills", "advancement": "advance_title", "trees": "tree_title",
                "talents": "advance_talents", "gear": "gear_title", "weapons": "fight_weapons"}
    guided = tx.execute("SELECT 1 FROM eote_creation WHERE character_id=?", (n,)).fetchone()
    for key, kind, control, section in tx.execute("""
        SELECT question_id, json_extract(snapshot,'$.terms.change.kind'),
               json_extract(snapshot,'$.terms.change.data.control'),
               json_extract(snapshot,'$.terms.change.data.section')
        FROM question_records
        WHERE kind='confirm' AND status='open' AND json_extract(snapshot,'$.until')>=?
          AND json_extract(snapshot,'$.asker') IN ('sheet','section_remove')
          AND json_extract(snapshot,'$.terms.character')=? AND json_extract(snapshot,'$.terms.do')='change'
        ORDER BY question_id
    """, (now, n)):
        label = steps.get(control) if kind == "step" else guided and sections.get(section)
        if label:
            yield Closure(f"guided:{key}", Msg("build_pending", action=Msg(label)), questions=(key,))


def clear(a, *keys):
    for key in keys:
        a.pop(key, None)


def reset(a, step):
    for key, source, _ in f.grants(a):
        if step == "species" or not source:
            clear(a, key)
    if step == "species":
        clear(a, "option")
    elif step == "career":
        clear(a, "basic", "spec", "bonus")
    else:
        clear(a, "bonus")
    clear(a, step)


def fit_picks(a):
    # Apply the new allowances in pick order. A species rank takes precedence
    # over a duplicate bonus pick, leaving the career pick intact (p. 92).
    limits = f.allowances(a)
    if "basic" in a:
        a["basic"] = a["basic"][:limits["career"]]
    if "bonus" in a:
        ranks = f.ranks(a)
        a["bonus"] = [k for k in a["bonus"] if ranks[k] <= 2][:limits["specialisation"]]


def removed(before, a):
    if "spec" in before and before["spec"] != a.get("spec") and (tree := f.spec(before)):
        yield tree["label"]
    if "option" in before and "option" not in a:
        yield f.option(before)["label"]
    for key in before:
        if key in ("basic", "bonus") or key.startswith("grant"):
            lost = [skill for skill in before[key] if skill not in a.get(key, ())]
            if lost:
                group = "grant" if key.startswith("grant") else key
                yield render("build_group_" + group) + " · " + f.names(lost)
    for key in before.get("extras", ()):
        if key not in a.get("extras", ()):
            yield f.find(f.obligation()["extras"], key)["label"]


def draw(call, a):
    # P. 39. A repeated type or another split cannot fill a distinct slot.
    rolls = a["rolls"] = []
    types = a["types"] = []
    needed = 1
    while len(types) < needed:
        face, = call.dice(1, 100)
        rolls.append(face)
        row = flow.band(face)
        if not row:
            needed = 2
        elif row["key"] not in types:
            types.append(row["key"])


def discard(call, text):
    return warning(call, loss=text, reason="discard", stamp=content().creation["digest"])


def replacement(a, key):
    if key == "roll" and f.labels(a):
        return f.debt(a)
    if key in ("mot_roll", "front"):
        lost = []
        for target in (("motive", "front") if key == "mot_roll" else ("front",)):
            if result := a.get(target):
                label = motivation.describe(result) or " · ".join(motivation.readings(result))
                for category in result.get("pair", ()):
                    label += " · " + f.find(motivation.categories(), category)["label"]
                lost.append(flow.word(target) + " · " + label)
        return " · ".join(lost)


def record(call, a, key, choice, fields):
    warnings = []
    before = (a.get("value"), f.costs(a)["cost"], "extras" in a)
    if key in ("party", "agreed"):
        if key == "party":
            a["players"] = int(choice)
            value = next(r["value"] for r in f.obligation()["party"] if r["players"] == int(choice))
        else:
            raw = fields["value"]
            try:
                value = counter_edit(Edit("value", "set", raw), Bounds(1, 999))
            except InvalidEdit:
                return refuse("build_range")
            clear(a, "players")
        if value != a.get("value"):
            clear(a, "larger")
        a["value"] = value
    elif key in ("type", "own", "roll"):
        clear(a, "own", "rolls", "larger")
        a["types"] = []
        if key == "type":
            a["types"].append(choice)
        elif key == "own":
            a["own"] = fields["label"].strip()
        else:
            draw(call, a)
    elif key.startswith("larger_"):
        a["larger"] = int(key[-1])
    elif key.startswith("extra_"):
        extras = a.setdefault("extras", [])
        code = key[6:]
        if code in extras:
            extras.remove(code)
        else:
            extras.append(code)
    elif key == "none":
        a["extras"] = []
    elif key in ("species", "career", "spec"):
        projected = a.copy()
        if key in a and choice != a[key]:
            reset(projected, key)
        projected[key] = choice
        if key == "species":
            fit_picks(projected)
        lost = list(removed(a, projected))
        if key == "career" and key in a:
            lost.insert(0, f.career(a)["label"])
        if lost:
            label = getattr(f, key)(projected)["label"]
            loss = render("build_" + key + "_loss", **{key: label}, items=escape(" · ".join(lost)))
            if issue := discard(call, loss):
                return issue
        a.clear()
        a.update(projected)
    elif key.startswith("form_"):
        a["option"] = key[5:]
    elif key == "take":
        a.update(fields)
    else:
        return refuse("build_invalid")
    if key == "take" and any(k.startswith("grant") for k in fields):
        fit_picks(a)
    after = (a.get("value"), f.costs(a)["cost"], "extras" in a)
    if after != before and a.get("value"):
        start, cost, settled = after
        total = start + cost
        if cost > start:
            warnings.append(render("build_extra_warning", cost=cost, start=start, total=total))
        if settled and total < 5:
            warnings.append(render("build_floor_note", total=total))
        if total > 100 and total != (before[0] or 0) + before[1]:
            warnings.append(render("build_group_note", total=total))
    flags = [Flag(text, "obligation", f.obligation_key(a)) for text in warnings]
    return warning(call, flags, stamp=content().creation["digest"])


def stamps(call):
    book = content()
    row = sheet.sheet(call.tx, call.character)
    saved = call.tx.execute("SELECT version,revision,answers FROM eote_creation WHERE character_id=?",
                            (call.character,)).fetchone()
    stamps = {table: (getattr(book, table) or {}).get("digest")
              for table in ("creation", "advancement", "trees", "gear")}
    stamps.update(revision=row["revision"], draft=saved[1], version=saved[0], answers=digest(saved[2]))
    if book.creation:
        stamps["sources"] = list(later.sources())
    return stamps


def section_result(call, result):
    if result.status == "needs":
        need = result.need
        return replace(result, need=replace(need, shown={**need.shown, **stamps(call)}))
    if result.status == "done":
        call.tx.execute("UPDATE eote_creation SET revision=(SELECT revision FROM characters WHERE character_id=?) "
                        "WHERE character_id=?", (call.character, call.character))
    return result


def apply(call, a):
    tx, n = call.tx, call.character
    row = sheet.sheet(tx, n)
    xp, credits = f.funds(a)
    species = f.species(a)
    values = dict(species=species["label"], career=f.career(a)["label"], specialisations=f.spec(a)["label"],
                  earned=xp, experience=xp, credits=credits)
    tx.execute("UPDATE eote_sheets SET species=?,career=?,specialisations=?,earned=?,experience=?,credits=? "
               "WHERE character_id=?", (*values.values(), n))
    lines = [Line(k, row[k], v) for k, v in values.items()]
    for code, value in species["scores"].items():
        tx.execute("INSERT INTO eote_scores VALUES(?,?,?)", (n, code, value))
        lines.append(Line("score:" + code, None, value))
    ranks, flags = f.ranks(a), f.flags(a)
    for code in dict.fromkeys((*flags, *ranks)):
        marked = int(code in flags)
        number = tx.execute("INSERT INTO eote_skills(character_id,code,rank,career_skill) VALUES(?,?,?,?)",
                            (n, code, ranks[code], marked)).lastrowid
        lines.extend((Line("skill", None, code, row=number), Line("rank", None, ranks[code], row=number),
                      Line("career_skill", None, marked, row=number)))
    for code, name in zip(species["talents"], f.talents(a)):
        number = tx.execute("INSERT INTO eote_talents(character_id,name,tree,tier,paid,code,granted) "
                            "VALUES(?,?,?,1,0,?,1)", (n, name, species["label"], code)).lastrowid
        lines.extend((Line("talent", None, name, row=number), Line("talent_code", None, code, row=number),
                      Line("talent_granted", None, 1, row=number)))
    lines.extend((Line("draft_name", None, row["name"]),
                  Line("foundation", None, f.identity(a) + " · " + f.obligation_line(a))))
    return lines


def save(call, a, stage):
    if "career" in a:
        a["tree_pin"] = f.tree_pin(a)
    else:
        a.pop("tree_pin", None)
    revise(call.tx, call.character)
    call.tx.execute("UPDATE eote_creation SET revision=revision+1, answers=?, stage=? WHERE character_id=?",
                    (json.dumps(a), stage, call.character))


def proposal(call, a, key):
    from eotebot import creation_undo
    tx, n = call.tx, call.character
    row = sheet.sheet(tx, n)
    if key == "undo":
        text = creation_undo.preview(tx, n, a, row)
    elif key == "apply":
        text = "\n".join((*f.foundation(a), render("build_preview")))
    elif not a.get("applied"):
        text = render("build_drop")
        if not a:
            raw, = tx.execute("SELECT answers FROM eote_creation WHERE character_id=?", (n,)).fetchone()
            text += "\n" + escape(saved_answers(raw, omit=("tree_pin",)))
    else:
        lines = [render("build_keep")]
        if key == "finish":
            lines = [render("sheet_confirm", name=escape(row["name"])),
                     *(line for _, line in later.warnings(tx, n, a, row, finishing=True)),
                     render("build_pocket", **content().creation["credits"]["pocket"]),
                     render("build_publish")]
        lines.append(render("build_overflow") if later.overflow(a, row) else render("build_record"))
        lines.append(escape(later.addition(a)))
        text = "\n".join(dict.fromkeys(lines))
    return Outcome("needs", need=Need((key,), text, stamps(call)))


def exit_draft(call, a, key):
    from eotebot import changes
    tx, n = call.tx, call.character
    row = sheet.sheet(tx, n)
    lines = [Line("creation", "applied" if a.get("applied") else "steps", key)]
    detail = Msg("build_switched") if not a.get("applied") else Msg("build_kept")
    if a.get("applied"):
        addition = later.addition(a)
        if later.overflow(a, row):
            detail = Msg("build_notes_full", line=escape(addition))
            lines.append(Line("manual_notes", None, addition))
        else:
            notes = "\n".join(filter(None, (addition, row["notes"])))
            tx.execute("UPDATE eote_sheets SET notes=? WHERE character_id=?", (notes, n))
            lines.append(Line("notes", row["notes"], notes))
    builds.ending(tx, n)
    tx.execute("DELETE FROM open_builds WHERE character_id=?", (n,))
    tx.execute("DELETE FROM eote_creation WHERE character_id=?", (n,))
    if key == "finish":
        dice = content().creation["credits"]["pocket"]
        faces = call.dice(dice["dice"], dice["sides"])
        total = sum(faces)
        tx.execute("UPDATE eote_sheets SET credits=credits+? WHERE character_id=?", (total, n))
        roll = render("build_money", **dice, faces=" + ".join(map(str, faces)), total=total)
        lines.extend((Line("credits", row["credits"], row["credits"] + total),
                      Line("draft_name", None, row["name"]), Line("creation_roll", None, roll),
                      Line("completed", None, f.identity(a) + " · " + f.obligation_line(a))))
        if not later.overflow(a, row):
            detail = Msg("build_complete", roll=roll)
    call.journal.event("creation", n, lines=tuple(lines))
    if key == "finish":
        return replace(changes.finish(call), detail=detail)
    revise(tx, n)
    return replace(sheet_done(n), detail=detail)


def restart(call):
    from eotebot import creation_undo
    tx, n = call.tx, call.character
    stage, raw = tx.execute("SELECT stage,answers FROM eote_creation WHERE character_id=?", (n,)).fetchone()
    # Use the stored values and the same return path as Undo. Never resolve old keys.
    losses = [render("build_restart_loss"), escape(saved_answers(raw, omit=("tree_pin",)))]
    lines = [Line("creation", stage, "restart")]
    if stage == "applied":
        removed = creation_undo.clear(tx, n, preview=not call.confirmed)
        lines.extend(removed)
        losses.append(render("build_lost_sheet", items=escape(", ".join(f"{v.key} {v.old}" for v in removed))))
    if issue := warning(call, loss="\n".join(losses), reason="discard", stamp=content().creation["digest"]):
        return issue
    tx.execute("DELETE FROM eote_creation WHERE character_id=?", (n,))
    revise(tx, n)
    begin(call)
    call.journal.event("creation", n, lines=tuple(lines))
    return sheet_done(n)


def handoff(call, a, key):
    from eotebot import changes, creation_undo
    if not a and key == "typed":
        # A paused draft cannot resolve old keys against the replacement tables.
        saved = call.tx.execute("""
            SELECT json_extract(j.value,'$.new') FROM eote_creation d JOIN events e USING(character_id),
                   json_each(e.lines) j
            WHERE d.character_id=? AND d.stage='applied' AND e.kind='creation'
              AND json_extract(j.value,'$.key')='guided_notes'
            ORDER BY e.event_id DESC LIMIT 1
        """, (call.character,)).fetchone()
        if saved:
            a = dict(applied=True, snapshot=saved[0])
    if key == "finish" and (problem := changes.finish_problem(call, guided=True)):
        return problem
    if not call.confirmed:
        return proposal(call, a, key)
    if key in ("typed", "finish"):
        return exit_draft(call, a, key)
    n = call.character
    if key == "apply":
        lines = apply(call, a)
        lines.append(Line("guided_notes", None, later.addition(a)))
        a.pop("undone", None)
        save(call, a, "applied")
        detail = Msg("build_applied", page=f.species(a)["page"])
    else:
        lines = creation_undo.clear(call.tx, n)
        a.pop("applied")
        a["undone"] = True
        save(call, a, "steps")
        detail = Msg("build_undone")
    call.journal.event("creation", n, lines=(Line("creation", "steps" if key == "apply" else "applied", key), *lines))
    return replace(sheet_done(n), detail=detail)


def update(call, a, key, choice, fields, lines):
    tx, n = call.tx, call.character
    row = sheet.sheet(tx, n)
    if key == "save":
        wound, strain = later.thresholds(a, sheet.scores(tx, n))
        tx.execute("UPDATE eote_sheets SET wound_threshold=?,strain_threshold=? WHERE character_id=?",
                   (wound, strain, n))
        lines.extend((Line("wound_threshold", row["wound_threshold"], wound),
                      Line("strain_threshold", row["strain_threshold"], strain)))
    elif key == "details":
        name, notes = fields["name"].strip(), fields.get("notes", row["notes"])
        tx.execute("UPDATE characters SET name=? WHERE character_id=?", (name, n))
        tx.execute("UPDATE eote_sheets SET notes=? WHERE character_id=?", (notes, n))
        lines.extend((Line("name", row["name"], name), Line("notes", row["notes"], notes)))
        a["details"] = True
    else:
        motivation.record(call, a, key, choice, fields, lines)
        lines.append(Line("guided_notes", None, later.addition(a)))
        if any(line.key == "creation_roll" for line in lines):
            lines.append(Line("draft_name", None, row["name"]))


def make(call, change):
    tx, n = call.tx, call.character
    step, key = change.data.get("step"), change.data.get("control")
    a = f.draft(tx, n)
    if a is None and key == "finish" and sheet.sheet(tx, n)["finished"]:
        return refuse("build_already")
    detail = change.data.get("detail", "")
    if (a is None or detail and (step not in ("species", "career", "spec") or detail != "swap" or a.get("applied")) or
            step != "review" and not any(s.key == step and s.available for s in flow.creation_steps(tx, n))):
        return refuse("build_invalid")
    panel = flow.step_view(tx, n, step, detail)
    fields, problem = checked_step(tx, panel, change, "build_invalid")
    if problem:
        return problem
    if key == "restart":
        return restart(call)
    if key in ("typed", "apply", "finish", "undo"):
        return handoff(call, a, key)
    choice = change.data.get("choice", "")
    if detail == "swap" and choice == a.get(key):
        return sheet_done(n, detail=Msg("build_unchanged"))
    if old := replacement(a, key):
        if issue := discard(call, render("build_replace", result=escape(old))):
            return issue
    before = a.copy()
    lines = [Line("creation", step, key, json.dumps(fields) if key == "take" else choice)]
    if a.pop("applied", False):
        update(call, a, key, choice, fields, lines)
        save(call, a, "applied")
    else:
        if issue := record(call, a, key, choice, fields):
            return issue
        save(call, a, "steps")
    if key == "roll":
        lines.append(Line("draft_name", None, sheet.sheet(tx, n)["name"]))
        lines.extend(Line("creation_roll", None, text) for text in flow.readings(a))
    call.journal.event("creation", n, lines=tuple(lines))
    if step == "motivation":
        lost = [flow.word(k) for k in ("motive", "front") if k in before and before[k] != a.get(k)]
        if lost:
            return replace(sheet_done(n), detail=Msg("build_cleared", items=", ".join(lost)))
    if key in ("species", "career", "spec", "party", "agreed", "take"):
        if dropped := " · ".join(removed(before, a)):
            return replace(sheet_done(n), detail=Msg("build_cleared", items=escape(dropped)))
    return sheet_done(n)


def receipts(tx, events, place):
    for event in events:
        row = tx.execute("SELECT character_id,lines FROM events WHERE event_id=? AND kind='creation'", (event,)).fetchone()
        if not row:
            continue
        lines = json.loads(row[1])
        values = {line["key"]: line["new"] for line in lines}
        if place == "channel" and "draft_name" in values:
            name = escape(values["draft_name"])
            if actor := values.get("pressed_by"):
                name += render("build_by", actor=actor)
            if "foundation" in values:
                yield render("build_summary", name=name, sheet=row[0], summary=escape(values["foundation"]))
            elif "completed" in values:
                yield render("build_final", name=name, sheet=row[0], summary=escape(values["completed"]),
                             roll=values["creation_roll"])
            else:
                yield from roll_receipt(lines, render("build_public", name=name, sheet=row[0]), escape)
