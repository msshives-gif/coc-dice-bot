"""Recheck each control and apply the complete foundation under the journal lock."""
from dataclasses import replace
import json

from engine.table.contracts import revise
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.records import Need, Outcome
from engine.table.steps import checked, roll_receipt
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed as escape

from eotebot import creation as flow, foundation as f, sheet
from eotebot.content import content
from eotebot.dice import digest


def begin(call):
    call.tx.execute("INSERT INTO eote_creation(character_id,revision,version,answers) "
                    "SELECT character_id,revision,?,? FROM characters WHERE character_id=?",
                    (content().creation["digest"], json.dumps({"types": []}), call.character))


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
    if "spec" in before and "spec" not in a and (tree := f.spec(before)):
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


def record(call, a, key, choice, fields):
    if key in ("party", "agreed"):
        if key == "party":
            a["players"] = int(choice)
            value = next(r["value"] for r in f.obligation()["party"] if r["players"] == int(choice))
        else:
            raw = fields["value"]
            if not raw.isascii() or not raw.isdecimal() or not 1 <= int(raw) <= 100:
                return refuse("build_range")
            value = int(raw)
            clear(a, "players")
        if value != a.get("value"):
            clear(a, "larger")
        a["value"] = value
        if "extras" in a:
            room = value
            kept = []
            for code in a["extras"]:
                cost = f.find(f.obligation()["extras"], code)["cost"]
                if cost <= room:
                    kept.append(code)
                    room -= cost
            a["extras"] = kept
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
        a[key] = choice
    elif key.startswith("form_"):
        a["option"] = key[5:]
    elif key.startswith("reset_"):
        reset(a, key[6:])
    elif key.startswith("undo_"):
        a[key[5:]].pop()
    else:
        group, _, code = key.partition("_")
        a[group] = [*a.get(group, ()), code]
    if key == "species" or key.startswith("grant"):
        fit_picks(a)


def proposal(call, a, key):
    book = content()
    row = sheet.sheet(call.tx, call.character)
    saved = call.tx.execute("SELECT version,revision,answers FROM eote_creation WHERE character_id=?",
                            (call.character,)).fetchone()
    stamps = {table: (getattr(book, table) or {}).get("digest")
              for table in ("creation", "advancement", "trees", "gear")}
    stamps.update(revision=row["revision"], draft=saved[1], version=saved[0], answers=digest(saved[2]))
    if key == "typed":
        return Outcome("needs", need=Need(("typed",), render("build_drop"), stamps))
    text = "\n".join((*f.foundation(a), render("build_preview")))
    return Outcome("needs", need=Need(("apply",), text, stamps))


def apply(call, a):
    tx, n = call.tx, call.character
    row = sheet.sheet(tx, n)
    xp, credits = f.funds(a)
    species = f.species(a)
    addition = f.notes(a)
    notes = "\n".join(filter(None, (addition, row["notes"])))
    fits = len(notes) <= sheet.TEXT["notes"]
    values = dict(species=species["label"], career=f.career(a)["label"], specialisations=f.spec(a)["label"],
                  earned=xp, experience=xp, credits=credits, notes=notes if fits else row["notes"])
    tx.execute("UPDATE eote_sheets SET species=?,career=?,specialisations=?,earned=?,experience=?,credits=?,notes=? "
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
    if not fits:
        lines.append(Line("manual_notes", None, addition))
    return lines


def handoff(call, a, key):
    if not call.confirmed:
        return proposal(call, a, key)
    tx, n = call.tx, call.character
    lines = apply(call, a) if key == "apply" else []
    tx.execute("DELETE FROM eote_creation WHERE character_id=?", (n,))
    revise(tx, n)
    call.journal.event("creation", n, lines=(Line("creation", "steps", key), *lines))
    if key == "typed":
        return replace(sheet_done(n), detail=Msg("build_switched"))
    row = f.species(a)
    notice = next(("\n" + render("build_notes_full", line=escape(line.new))
                   for line in lines if line.key == "manual_notes"), "")
    return replace(sheet_done(n), detail=Msg("build_applied", wound=row["wound"], strain=row["strain"],
                                            page=row["page"], spending=f.spending(a), notice=notice,
                                            **content().creation["credits"]["pocket"]))


def make(call, change):
    tx, n = call.tx, call.character
    step, key = change.data.get("step"), change.data.get("control")
    a = f.draft(tx, n)
    if (a is None or change.data.get("detail") or
            step != "review" and not any(s.key == step and s.available for s in flow.order(a))):
        return refuse("build_invalid")
    fields, problem = checked(flow.view(a, step), change, "build_invalid")
    if problem:
        return problem
    if key in ("typed", "apply"):
        return handoff(call, a, key)
    choice = change.data.get("choice", "")
    before = a.copy()
    if issue := record(call, a, key, choice, fields):
        return issue
    revise(tx, n)
    tx.execute("UPDATE eote_creation SET revision=revision+1, answers=? WHERE character_id=?", (json.dumps(a), n))
    lines = [Line("creation", step, key, choice)]
    if key == "roll":
        lines.append(Line("draft_name", None, sheet.sheet(tx, n)["name"]))
        lines.extend(Line("creation_roll", None, text) for text in flow.readings(a))
    call.journal.event("creation", n, lines=tuple(lines))
    if key in ("species", "party", "agreed") or key.startswith(("grant", "reset_")):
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
            if "foundation" in values:
                yield render("build_summary", name=name, sheet=row[0], summary=escape(values["foundation"]))
            else:
                yield from roll_receipt(lines, render("build_public", name=name, sheet=row[0]), escape)
