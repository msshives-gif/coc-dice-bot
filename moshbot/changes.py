"""Owner edits under the journal lock. Sheet consequences use the same value writers."""

from engine.table.exceptions_log import Flag, warning
from engine.text.post_text import escape_typed
from engine.table.changes import InvalidEdit, copy_name, counter_edit, text_edit, valid_name
from engine.table.contracts import revise
from engine.table.journal import Line
from engine.table.outcomes import direct_message, finish_refusal, refuse, sheet_deleted, sheet_done, typed_copy
from engine.table.records import Outcome
from engine.text.i18n import Msg, render

from moshbot import accounts, campaigns, care, combat, contract_log, contractors, creation, creation_changes, death, downtime, enemies, gear, horrors, sheet, ships, warden
from moshbot.content import content


def start_sheet(call, name, variant):
    if variant == "enemy":
        return enemies.start(call, name)
    if variant == "ship":
        return ships.start(call, name)
    if variant == "contractor":
        return contractors.start(call, name)
    if variant == "horror":
        return horrors.start(call, name)
    if not valid_name(name) or variant != "mosh":
        return refuse("sheet_bad_name")
    guided = (call.action.data.get("values") or {}).get("guided")
    if guided and not content().creation:
        return refuse("build_off")
    floor = content().rules["minimum"]
    call.tx.execute("INSERT INTO mosh_sheets(character_id,stress,minimum) VALUES(?,?,?)",
                    (call.character, floor, floor))
    if guided:
        creation_changes.begin(call)
    else:
        call.tx.execute("INSERT INTO mosh_origins(character_id,method) VALUES(?,'typed')", (call.character,))
    if raw := (call.action.data.get("values") or {}).get("pdf"):
        from moshbot import character_pdf  # Import uses the typed writers in this module.
        return character_pdf.draft(call, raw)
    call.journal.event("create", call.character, lines=(Line("name", None, name), Line("stress", None, floor),
                                                      Line("minimum", None, floor)))
    return sheet_done(call.character)


def finish_sheet(call):
    if creation.draft(call.tx, call.character) is not None:
        return refuse("build_busy")
    row = sheet.sheet(call.tx, call.character)
    if refusal := finish_refusal(row["finished"], "sheet_ready"):
        return refusal
    absent = sheet.required(row, sheet.scores(call.tx, call.character))
    if absent:
        return refuse("sheet_missing", fields=", ".join(absent))
    if not row["career"]:
        if not call.confirmed:
            return Outcome("needs", need=sheet.creation_state(call.tx, call.character).need)
        warning(call, [Flag(render("sheet_blank_note"), "blank", "career")])
    call.tx.execute("UPDATE mosh_sheets SET finished=1 WHERE character_id=?", (call.character,))
    revise(call.tx, call.character)
    call.journal.event("finish", call.character, lines=(Line("finished", 0, 1),))
    return sheet_done(call.character)


def exception_active(tx, n, field, value):
    if field.startswith("score:"):
        return sheet.scores(tx, n).get(field[6:]) == value
    if field == "blank":
        return not sheet.sheet(tx, n)["career"]
    if field == "career":
        return sheet.sheet(tx, n)["career"] == value and value not in content().classes
    draft = creation.draft(tx, n)
    if field == "loadout":
        return (draft.get("class") if draft is not None else sheet.sheet(tx, n)["career"]) == value
    if field == "skill":
        known = (set(creation.skills(draft)) if draft and creation.career(draft)
                 else set(sheet.learned(tx, n).values()))
        return value in known and creation.prerequisite(value, known)
    return False


def class_name(field, old, warnings):
    name = text_edit(field, 40)
    if not name:
        if old:
            raise InvalidEdit(field.key)
        return old
    for installed in content().classes:
        if name.casefold() == installed.casefold():
            return installed
    if name != old:
        warnings.append(Flag(render("sheet_custom", name=escape_typed(name)), "career", name))
    return name


def copy_sheet(call, source, target):
    if why := ships.redirect(call.tx, source, call.actor, call.channel) or contractors.redirect(call.tx, source, call.actor, call.channel, copy=True):
        return refuse(why.code, **why.params)
    if enemies.card(call.tx, source):
        return refuse("enemy_only")
    if horrors.card(call.tx, source):
        return refuse("horror_copy")
    guided = creation.draft(call.tx, source) is not None
    tx = call.tx
    name = copy_name(call.tx, target)
    if name is None:
        return refuse("sheet_bad_name")
    tx.execute("INSERT INTO mosh_sheets SELECT ?,finished,career,health,max_health,wounds,max_wounds,"
               "stress,minimum,notes FROM mosh_sheets WHERE character_id=?", (target, source))
    tx.execute("INSERT INTO mosh_origins SELECT ?,coalesce(method,'typed'),coalesce(class_changed,0) "
               "FROM mosh_sheets LEFT JOIN mosh_origins USING(character_id) WHERE character_id=?",
               (target, source))
    tx.execute("INSERT INTO mosh_scores SELECT ?,code,score FROM mosh_scores WHERE character_id=?", (target, source))
    tx.execute("INSERT INTO mosh_accounts SELECT ?,credits,debtors,survived,response FROM mosh_accounts "
               "WHERE character_id=?", (target, source))
    tx.execute("INSERT INTO mosh_debt_relief SELECT ?,absorbed FROM mosh_debt_relief WHERE character_id=?",
               (target, source))
    rows = {"mosh_skills": {}, "mosh_conditions": {}}
    for n, code in sheet.learned(tx, source).items():
        rows["mosh_skills"][n] = tx.execute("INSERT INTO mosh_skills(character_id,code) VALUES(?,?)",
                                           (target, code)).lastrowid
    for n, code, note in tx.execute("SELECT condition_id,code,note FROM mosh_conditions "
                                    "WHERE character_id=? ORDER BY condition_id", (source,)).fetchall():
        rows["mosh_conditions"][n] = add_condition(tx, target, note, code)
    if copied := gear.copy(tx, source, target):
        rows["mosh_weapons"] = copied
    balance = accounts.account(tx, source)["credits"]
    call.journal.event("copy", source, lines=(Line("copy_name", None, name), Line("opening", None, balance, row=target)))
    return typed_copy(target, rows, guided, "build_copied")


def forget_sheet(call, character):
    if why := campaigns.delete_refusal(call.tx, character):
        return Outcome("refused", why)
    name = (sheet._card(call.tx, character) or sheet.sheet(call.tx, character))["name"]
    call.journal.event("delete", character, lines=(Line("name", name, None),))
    return sheet_deleted(name, "sheet_deleted")


def add_condition(tx, character, note, code=None):
    return tx.execute("INSERT INTO mosh_conditions(character_id,code,note) VALUES(?,?,?)",
                      (character, code, note)).lastrowid


def save(tx, character, row, numbers):
    tx.execute("UPDATE characters SET name=? WHERE character_id=?", (row["name"], character))
    tx.execute("UPDATE mosh_sheets SET career=?,health=?,max_health=?,wounds=?,max_wounds=?,stress=?,"
               "minimum=?,notes=? WHERE character_id=?", (*[row[k] for k in sheet.COLUMNS[1:]], character))
    tx.executemany("INSERT INTO mosh_scores VALUES(?,?,?) ON CONFLICT(character_id,code) "
                   "DO UPDATE SET score=excluded.score", [(character, k, v) for k, v in numbers.items()])
    revise(tx, character)


def valid_stress(row):
    return 0 <= row["minimum"] <= row["stress"] <= content().rules["cap"]


def valid_health(row):
    health = row["health"] or 0
    return (health >= 0 and (row["wounds"] or 0) >= 0
            and (row["max_health"] is None or row["max_health"] >= max(1, health)))


def edit(call, change):
    tx, character = call.tx, call.character
    row, numbers = sheet.sheet(tx, character), sheet.scores(tx, character)
    form, allowed = sheet.score_box().resolve(change.data.get("form"), sheet.forms())
    if form == "reminder":
        if len(change.fields) != 1:
            return refuse("sheet_invalid")
        field, = change.fields
        note = field.value
        if (field.key != "reminder" or field.row is not None or field.op != "set"
                or not isinstance(note, str) or not note.isprintable() or not 0 < len(note.strip()) <= 140):
            return refuse("hint_reminder")
        n = add_condition(tx, character, note.strip(), "private")
        revise(tx, character)
        call.journal.event("reminder", character, lines=(Line("condition", None, note.strip(), row=n),))
        return sheet_done(character)
    lines, warnings = [], []
    for field in change.fields:
        key, value = field.key, field.value
        if key not in allowed or field.row is not None:
            return refuse("sheet_invalid")
        ops = sheet.edit_ops(key)
        if field.op not in ops:
            return refuse("sheet_invalid")
        if key == "name":
            if not valid_name(value):
                return refuse("sheet_bad_name")
        elif key == "career":
            try:
                value = class_name(field, row["career"], warnings)
            except InvalidEdit:
                return refuse("sheet_invalid")
        else:
            try:
                if key == "notes":
                    value = text_edit(field, 400, verbatim=True)
                else:
                    value = counter_edit(field, ops[field.op], numbers.get(key[6:]), absolute=True,
                                         warnings=warnings, label=content().scores.get(key[6:]))
            except InvalidEdit:
                if key.startswith("score:"):
                    return Outcome("refused", sheet.invalid_score(key[6:], value))
                return refuse("sheet_invalid")
            if key == "max_wounds" and value < 0:
                return refuse("sheet_bounds")
        dest, name = (numbers, key[6:]) if key.startswith("score:") else (row, key)
        if value != dest.get(name):
            lines.append(Line(key, dest.get(name), value))
            dest[name] = value
    if not valid_stress(row):
        return refuse("sheet_floor", cap=content().rules["cap"])
    if row["minimum"] < accounts.contribution(tx, character):
        return accounts.floor_refusal(tx, character, row["minimum"])
    if not valid_health(row):
        return refuse("sheet_bounds")
    if issue := warning(call, warnings):
        return issue
    if lines:
        save(tx, character, row, numbers)
        care.note_fill(tx, character, row, lines, "sheet")
        call.journal.event("edit", character, lines=tuple(lines))
    return sheet_done(character)


def make_change(call, change):
    if change.kind == "enemy_new":
        return enemies.new(call, change.data)
    if change.kind == "enemy":
        return enemies.change(call, change.data)
    if change.target and enemies.card(call.tx, change.target):
        return refuse("enemy_only")
    if change.kind == "manifest" and change.target:
        from moshbot import manifest  # The proposal uses ship writers.
        return manifest.propose(call, change.data, ships.card(call.tx, change.target))
    if change.kind in ("ship_new", "manifest"):
        return ships.new(call, change.data)
    if change.kind == "ship":
        return ships.change(call, change.data)
    if why := ships.redirect(call.tx, change.target, call.actor, call.channel):
        return refuse(why.code, **why.params)
    if change.kind == "hire":
        return contractors.hire(call, change.data)
    if change.kind == "contractor":
        return contractors.change(call, change.data)
    if why := contractors.redirect(call.tx, change.target, call.actor, call.channel):
        return refuse(why.code, **why.params)
    if change.kind == "horror":
        return horrors.change(call, change.data)
    if change.target and horrors.card(call.tx, change.target):
        return refuse("horror_only")
    if change.kind == "vitals":
        return death.change(call, change.data)
    if change.kind in ("gm", "crew"):
        return warden.change(call, change)
    tx, character = call.tx, call.character
    if not character or call.authority != "owner":
        return Outcome("refused", "not_yours")
    draft = creation.draft(tx, character)
    if change.kind == "step":
        return creation_changes.make(call, change, draft, save)
    if draft is not None:
        return refuse("build_busy")
    if change.kind == "dock":
        if "operation" in change.data:
            return refuse("sheet_invalid")
        return downtime.change(call, change.data)
    if change.kind == "procedure":
        return care.begin(call, care.prepare(call, change.data))
    if change.kind == "care":
        return care.settle(call, change)
    if (change.kind == "damage" or change.data.get("form") in gear.FORMS
            or change.data.get("section") in ("weapons", "armour")):
        return combat.change(call, change)
    if change.kind == "edit":
        return edit(call, change)
    section, n = change.data.get("section"), change.data.get("row")
    if change.kind == "take" and section == change.data.get("list") == "skills":
        code = change.data.get("entry")
        if code not in content().skills or code in sheet.learned(tx, character).values():
            return refuse("sheet_known")
        known = set(sheet.learned(tx, character).values())
        if issue := warning(call, creation.skill_flags([code], known)):
            return issue
        n = tx.execute("INSERT INTO mosh_skills(character_id,code) VALUES(?,?)", (character, code)).lastrowid
        call.journal.event("learn", character, lines=(Line("skill", None, code, row=n),))
    elif change.kind == "suspend" and section == "skills" and n in sheet.learned(tx, character):
        code = sheet.learned(tx, character)[n]
        effects = list(sheet.active(tx, character))
        pending = next(((i, text) for (i, text), (k, _) in zip(sheet.conditions(tx, character), effects)
                        if k == "mute"), None)
        if not pending:
            return Outcome("refused", "out_of_date")
        i, old = pending
        note = render("sheet_suspended", name=old.partition(" · ")[0], skill=content().skills[code]["name"])
        tx.execute("UPDATE mosh_conditions SET code=?, note=? WHERE character_id=? AND condition_id=?",
                   ("mute:" + code, note, character, i))
        call.journal.event("suspend", character, lines=(Line("condition", old, note, row=i),))
    elif change.kind == "remove" and section == "skills" and n in sheet.learned(tx, character):
        code = sheet.learned(tx, character)[n]
        known = set(sheet.learned(tx, character).values())
        lost = [k for k in sorted(known - {code}) if not creation.prerequisite(k, known)]
        if notes := creation.skill_flags(lost, known - {code}):
            if issue := warning(call, notes, render("skill_drop", name=content().skills[code]["name"]), reason="remove"):
                return issue
        tx.execute("DELETE FROM mosh_skills WHERE character_id=? AND skill_id=?", (character, n))
        call.journal.event("forget", character, lines=(Line("skill", code, None, row=n),))
    elif change.kind == "remove" and section == "conditions" and n in dict(sheet.conditions(tx, character)):
        note = dict(sheet.conditions(tx, character))[n]
        tx.execute("DELETE FROM mosh_conditions WHERE character_id=? AND condition_id=?", (character, n))
        care.target_cleared(tx, character, "sheet", condition=n)
        call.journal.event("clear", character, lines=(Line("condition", note, None, row=n),))
    else:
        return Outcome("refused", "out_of_date")
    revise(tx, character)
    return sheet_done(character)


def tell(tx, result, viewer, place):
    if (lines := direct_message(result, place)) is not None:
        return lines
    events = result.events if isinstance(result, Outcome) else result
    if (notice := enemies.receipts(tx, events, viewer, place)) is not None:
        return notice
    if (notice := contract_log.receipts(tx, events, place)) is not None:
        return notice
    if notice := ships.receipts(tx, events, place):
        return notice
    if rolls := tuple(creation_changes.receipts(tx, events)):
        return rolls
    if lines := tuple(death.receipts(tx, events)):
        return lines
    notify = result.notify if place == "channel" and isinstance(result, Outcome) else ()
    if signed := tuple(warden.receipts(tx, events, notify)):
        return signed
    if lines := tuple(downtime.receipts(tx, events, place)):
        return lines
    if lines := tuple(combat.receipts(tx, events, notify)):
        return lines
    return (Msg("sheet_saved"),) if place == "private" else ()


def retire(n, tx, item, deleting):
    from engine.table.housekeeping import retire_reading
    if item.kind in ("panic", "overflow", "choice", "draw", "relief"):
        label = Msg("retire_" + item.kind, number=item.details["number"])
        return retire_reading(tx, n, item, label)


def housekeeping(tx, n, old, new, campaign, now=None, *, apply=False, revisions=None):
    """Move the hiring player's rights while preserving third-party controllers and signed history."""
    from engine.table.housekeeping import Policy
    from moshbot import wages

    if revisions:
        before, after = revisions
        tx.execute("UPDATE mosh_drafts SET revision=? WHERE character_id=? AND manual=0 AND revision=? "
                   "AND EXISTS (SELECT 1 FROM mosh_sheets WHERE character_id=? AND finished=0)", (after, n, before, n))
        return
    hires = tx.execute("""
        SELECT k.character_id, c.owner, k.controller, k.campaign_id,
               k.status='serving' AND k.wounds<k.max_wounds
        FROM mosh_contractors k JOIN characters c USING(character_id)
        WHERE k.hirer=? AND (c.owner=? OR k.controller=?) ORDER BY k.character_id
    """, (n, old, old)).fetchall()
    if apply:
        for contractor, owner, controller, _, _ in hires:
            if owner == old:
                tx.execute("UPDATE characters SET owner=? WHERE character_id=?", (new, contractor))
            if controller == old:
                tx.execute("UPDATE mosh_contractors SET controller=? WHERE character_id=?", (new, contractor))
            revise(tx, contractor)
        return
    notes = []
    payers = [i for i, owner, _, _, _ in hires if owner == old]
    quotes = [i for i in payers if wages.pending(tx, i)]
    visible = [i for i, _, _, cid, serving in hires if cid == campaign and serving]
    if visible:
        notes.append(Msg("give_contract", cards=", ".join(f"#{i}" for i in visible)))
    visible_quotes = [i for i in quotes if i in visible]
    if visible_quotes:
        notes.append(Msg("give_quotes", cards=", ".join(f"#{i}" for i in visible_quotes)))
    if tx.execute("SELECT 1 FROM mosh_ship_crew WHERE character_id=?", (n,)).fetchone():
        notes.append(Msg("give_berth"))
    from engine.table import recovery, results, shown_ids
    from moshbot.rolls import obligations, unfinished

    blocks = []
    for channel, in tx.execute("SELECT DISTINCT channel FROM tests WHERE character_id=? AND visibility='public'",
                               (n,)):
        if test := unfinished(tx, n, channel):
            number = shown_ids.shown(tx, test)
            for kind, label, control in obligations(results.recorded_test(tx, test)):
                blocks.append(recovery.Item(kind, test, recovery.NEVER, "owner", control, "give_panic",
                                            f"{label} #{number}", details=dict(number=number, channel=channel)))
    return Policy(retire=lambda db, item, deleting: retire(n, db, item, deleting),
                  notes=tuple(notes), follows=("crew_check",), personal=("ship_reading",), blockers=tuple(blocks),
                  retirement_work=death.retirement_work, seal=death.seal_item, reviews=dict(review_contractor_payer=len(payers), review_wage_quotes=len(quotes)))
