"""After Apply, read purchases and thresholds from the live sheet."""
from dataclasses import replace

from engine.storage import builds
from engine.table import contracts as c
from engine.table.steps import Control, Finding, Panel, Step, Subpage, Target
from engine.text.i18n import render
from engine.text.post_text import escape_lines, escape_typed as escape

from eotebot import creation_undo, foundation as f, gear, motivation, sheet, sheet_rows
from eotebot.content import content
from eotebot.creation import button, panel, typed, word


# Permanent addresses for posted links, independent of optional rank groups.
CODES = {key: i for i, key in enumerate((
    "obligation", "extras", "species", "career", "spec", "ranks", "basic", "bonus", "outside_pick",
    "apply", "xp_step", "thresholds", "motivation", "shopping"), 1)}
SECTIONS = {1: "skills", 2: "advancement", 3: "trees", 4: "gear", 5: "talents", 6: "weapons"}


def editor_valid(tx, n, detail):
    return (isinstance(detail, Subpage) and detail.key in SECTIONS and not detail.first and not detail.second
            and (detail.key != 4 or bool(content().gear)) and (detail.key != 6 or bool(content().combat))
            and bool((f.draft(tx, n) or {}).get("applied")))


def link(index, label):
    return Control(SECTIONS[index], render(label), to=Target("editor", Subpage(index)))


def sections(parts, row):
    for part in parts:
        if part.key in SECTIONS.values():
            step = "shopping" if part.key in ("gear", "weapons") else "xp_step"
            part = replace(part, step_return=(step, word("back")))
            if part.key == "advancement":
                part = replace(part, links=tuple(link for link in part.links if link[0] != "talent"))
            elif part.key == "trees":
                part = replace(part, layouts=None, links=(*part.links, ("owned", render("advance_talents"), False)))
            elif part.key == "skills":
                part = replace(part, intro=word("skills_hint"))
            elif part.key == "talents":
                part = replace(part, intro=word("talents_hint"), empty=render("advance_empty"))
            elif part.key == "gear":
                part = replace(part, intro="\n".join((word("gear_hint" if part.pick else "cost_edit"),
                                                     word("armour_note"), render("fight_attach"))))
            elif part.key == "weapons":
                part = replace(part, intro=word("weapon_cost") + "\n" + part.intro,
                               buttons=(*part.buttons, ("form:adjust_credits", render("form_adjust_credits"))))
            if part.key != "talents":
                balance = word("credits_left", credits=row["credits"]) if step == "shopping" else word("xp_left", xp=row["experience"])
                part = replace(part, intro="\n".join(filter(None, (balance, part.intro))))
        yield part


def sources():
    # Core p. 94. Resolve by key even for older drafts that saved positional sources.
    book = content()
    return book.soak, book.strain


def thresholds(a, numbers):
    wound, strain = sources()
    species = f.species(a)
    return (species["wound"] + numbers[wound], species["strain"] + numbers[strain])


def thresholds_changed(tx, n, a, row):
    return thresholds(a, sheet.scores(tx, n)) != (row["wound_threshold"], row["strain_threshold"])


def threshold_lines(tx, a, row, numbers):
    species = f.species(a)
    book = content()
    for field, key, total in zip(("wound", "strain"), sources(),
                                 thresholds(a, numbers)):
        yield word("formula", label=sheet.label(field + "_threshold"), base=species[field],
                   stat=book.characteristics[key], score=numbers[key], total=total,
                   saved=row[field + "_threshold"] or "—")
    yield word("protection", base=numbers[book.soak], **gear.current(tx, row))
    yield word("effects", page=species["page"])


def addition(a):
    if "snapshot" in a:
        return a["snapshot"]
    return "\n".join((f.notes(a), *motivation.notes(a)))


def room(a):
    return max(0, sheet.TEXT["notes"] - len(addition(a)) - 1)


def overflow(a, row):
    return len("\n".join(filter(None, (addition(a), row["notes"])))) > sheet.TEXT["notes"]


def order(tx, n, a):
    row = sheet.sheet(tx, n)
    steps = [Step("apply", word("apply"), word("locked"), code=CODES["apply"])]
    missing = not row["wound_threshold"] or not row["strain_threshold"]
    steps.append(Step("xp_step", word("xp_step"), word("to_spend", xp=row["experience"]),
                      code=CODES["xp_step"], resume=missing))
    steps.append(Step("thresholds", word("thresholds"), missing=(word("save"),) if missing else (),
                      code=CODES["thresholds"], resume=not missing and thresholds_changed(tx, n, a, row)))
    need = motivation.missing(a)
    steps.append(Step("motivation", word("motivation"), missing=(need,) if need else (),
                      code=CODES["motivation"]))
    steps.append(Step("shopping", word("shopping"), word("balance", credits=row["credits"]),
                      code=CODES["shopping"], resume=not a.get("details")))
    return tuple(replace(step, stage=(i, 11)) for i, step in enumerate(steps, 7))


def warnings(tx, n, a, row, *, finishing=False):
    if not row["wound_threshold"] or not row["strain_threshold"]:
        yield "thresholds", word("save")
    elif thresholds_changed(tx, n, a, row):
        yield "thresholds", word("again_finish" if finishing else "again")
    if need := motivation.missing(a):
        yield "motivation", need
    from eotebot.advancement import raise_price
    book = content().advancement
    if book and any(score < book["characteristic_cap"] and raise_price(book, score) <= row["experience"]
                    for score in sheet.scores(tx, n).values()):
        yield "xp_step", word("unspent", xp=row["experience"])
    if content().gear:
        for held in sheet_rows.rows(tx, n, "gear").values():
            if not held["worn"] and (item := gear.armour(held)):
                yield "shopping", render("build_protection_note", item=escape(held["name"]), soak=item["soak"], defence=item["defence"])
    taken = sheet.skills(tx, n)
    for key, keys, _ in f.grants(a):
        if not keys:
            changed = [k for k in a[key] if taken.get(k, {}).get("career_skill")]
            if changed:
                yield "xp_step", word("recheck", skills=f.names(changed))
    if overflow(a, row):
        yield "shopping", word("overflow")
    yield from creation_undo.corrections(tx, n)
    if finishing and sheet_rows.rows(tx, n, "weapons").keys() - set(creation_undo.paid_weapons(tx, n)):
        yield "shopping", word("weapon_cost")


def weapons():
    return word("weapon_cost" if content().combat else "weapon_manual")


def review(tx, n, a, row):
    findings = []
    stages = {step.key: step for step in order(tx, n, a)}
    issues = list(warnings(tx, n, a, row))
    for key, info in (("apply", escape(f.identity(a) + " · " + f.obligation_line(a))),
                      ("xp_step", word("available", xp=row["experience"])),
                      ("thresholds", word("saved", wound=row["wound_threshold"] or "—",
                                          strain=row["strain_threshold"] or "—")),
                      ("motivation", "\n".join(map(escape, motivation.notes(a)))),
                      ("shopping", "\n".join((word("balance", credits=row["credits"]), weapons(), word("ship"))))):
        missing = stages[key].missing
        notes = [info, *(text for target, text in issues if target == key and text not in missing)]
        findings.append(Finding(key, word(key), Target(key), "\n".join(filter(None, notes)), missing=missing))
    ready = not any(step.missing for step in stages.values())
    return Panel((typed(),), findings=tuple(findings),
                 finish=Control("finish", render("sheets_finish"), confirm=True,
                                finished_notice=word("already"), disabled=not ready))


def shopping(a, row, *, shared=False):
    left = room(a)
    lines = [word("market"), weapons(), word("ship"), word("pocket", **content().creation["credits"]["pocket"])]
    if shared:
        lines.append(word("shared_notes"))
    if form := f.option(a):
        lines.append(word("equipment", label=form["label"], page=f.species(a)["page"]))
    controls = []
    if content().gear:
        controls.append(link(4, "gear_title"))
    else:
        lines.append(word("no_gear"))
    if content().combat:
        controls.append(link(6, "fight_weapons"))
    fields = [c.FormField("name", "", maximum=70, required=True, caption=word("name"), initial=row["name"])]
    if left:
        fields.append(c.FormField("notes", "", maximum=max(left, len(row["notes"])), paragraph=True,
                                  initial=row["notes"], caption=word("personal", room=left)))
    if overflow(a, row):
        lines.append(word("overflow"))
    if row["notes"]:
        lines.append(escape_lines(row["notes"]))
    controls.append(button("details", fields=tuple(fields), kind="step"))
    return panel(controls, *lines)


def view(tx, n, a, key):
    row = sheet.sheet(tx, n)
    if key == "review":
        return review(tx, n, a, row)
    if key == "xp_step":
        return panel([link(1, "sheet_skills"), link(2, "advance_title"), link(3, "tree_title")],
                     *((f.spending(a),) if f.obligation_total(a) > 100 else ()),
                     word("spend_skills"), word("spend_stats"), word("spend_trees"), word("carry"))
    if key == "thresholds":
        return panel([button("save", kind="commit")], *threshold_lines(tx, a, row, sheet.scores(tx, n)))
    if key == "motivation":
        return motivation.view(a, shared=bool(builds.read(tx, n)))
    if key == "shopping":
        return shopping(a, row, shared=bool(builds.read(tx, n)))
    return panel([Control("undo", word("reset"), confirm=True)], *f.foundation(a))
