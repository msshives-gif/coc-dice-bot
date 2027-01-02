"""Owner writes. Check the new values together before saving a form."""
from dataclasses import replace

from engine.table import pings
from engine.table import signed
from engine.table.exceptions_log import Flag, warning
from engine.table.changes import InvalidEdit, copy_name, counter_edit, text_edit, valid_name
from engine.table.contracts import Bounds, revise
from engine.table.journal import Line
from engine.table.outcomes import direct_message, finish_refusal, refuse, sheet_deleted, sheet_done, typed_copy
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed

from eotebot import cards, creation_changes, foundation, minions, sheet, sheet_rows, weapons
from eotebot.content import content


def start_sheet(call, name, variant):
    if not valid_name(name) or variant not in ("eote", *cards.KINDS):
        return refuse("sheet_bad_name")
    call.tx.execute("INSERT INTO eote_sheets(character_id) VALUES(?)", (call.character,))
    if variant == "minion" and not content().recovery:
        return refuse("recovery_missing")
    if variant in cards.KINDS:
        if not content().combat:
            return refuse("fight_missing")
        cards.create(call)
    values = call.action.data.get("values") or {}
    if values.get("guided"):
        if values.get("pdf") or variant != "eote":
            return refuse("build_usage")
        if not content().creation:
            return refuse("build_unavailable")
        creation_changes.begin(call)
    if raw := values.get("pdf"):
        from eotebot import character_pdf
        return character_pdf.draft(call, raw)
    call.journal.event("create", call.character, lines=(Line("name", None, name),))
    return sheet_done(call.character)


def finish_problem(call, *, guided=False):
    tx, character = call.tx, call.character
    row = sheet.sheet(tx, character)
    if refusal := finish_refusal(row["finished"], "sheet_ready"):
        return refusal
    if not guided and foundation.draft(tx, character) is not None:
        return refuse("build_blocked")
    if absent := (sheet.missing if guided else sheet.required)(row, sheet.scores(tx, character)):
        return refuse("sheet_missing", fields=", ".join(absent))


def finish_sheet(call):
    if problem := finish_problem(call):
        return problem
    if not call.confirmed:
        return Outcome("needs", need=sheet.creation_state(call.tx, call.character).need)
    if absent := sheet.missing(sheet.sheet(call.tx, call.character), sheet.scores(call.tx, call.character)):
        row = sheet.sheet(call.tx, call.character)
        warning(call, [Flag(render("sheet_blank_note", fields=sheet.label(k)), "blank", k)
                       for k in ("species", "career") if not row[k]])
    return finish(call)


def finish(call):
    tx, character = call.tx, call.character
    tx.execute("UPDATE eote_sheets SET finished=1 WHERE character_id=?", (character,))
    revise(tx, character)
    call.journal.event("finish", character, lines=(Line("finished", 0, 1),))
    return sheet_done(character)


def exception_active(tx, n, field, value):
    if field.startswith("score:"):
        return sheet.scores(tx, n).get(field[6:]) == value
    if field == "blank":
        return not sheet.sheet(tx, n)[value]
    if field == "obligation":
        draft = foundation.draft(tx, n)
        if draft and "value" in draft:
            return value == foundation.obligation_key(draft)
        return value in sheet.sheet(tx, n)["notes"].splitlines()
    return False


def copy_sheet(call, source, target):
    tx = call.tx
    name = copy_name(tx, target)
    if name is None:
        return refuse("sheet_bad_name")
    columns = ",".join(sheet.STORED)
    tx.execute(f"INSERT INTO eote_sheets(character_id,{columns}) SELECT ?,{columns} "
               "FROM eote_sheets WHERE character_id=?", (target, source))
    tx.execute("INSERT INTO eote_scores SELECT ?,code,score FROM eote_scores WHERE character_id=?", (target, source))
    tx.execute("INSERT INTO eote_cards SELECT ?,campaign_id FROM eote_cards WHERE character_id=?", (target, source))
    rows = {}
    for key, skill in sheet.skills(tx, source).items():
        rows[skill["skill_id"]] = tx.execute(
            "INSERT INTO eote_skills(character_id,code,rank,career_skill) VALUES(?,?,?,?)",
            (target, key, skill["rank"], skill["career_skill"])).lastrowid
    call.journal.event("copy", source, lines=(Line("copy_name", None, name),))
    copied = {"eote_skills": rows, **{k: v for k, v in sheet_rows.copy(tx, source, target).items() if v}}
    return typed_copy(target, copied, foundation.draft(tx, source) is not None, "build_copied")


def forget_sheet(call, character):
    from eotebot import hits

    if why := hits.delete_refusal(call.tx, character, call.now):
        return Outcome("refused", why)
    name = sheet.sheet(call.tx, character)["name"]
    call.journal.event("delete", character, lines=(Line("name", name, None),))
    return sheet_deleted(name, "sheet_deleted")


def save_scores(tx, character, numbers):
    tx.executemany("INSERT INTO eote_scores VALUES(?,?,?) ON CONFLICT(character_id,code) "
                   "DO UPDATE SET score=excluded.score", [(character, k, v) for k, v in numbers.items()])


def save_details(tx, character, row):
    tx.execute("UPDATE characters SET name=? WHERE character_id=?", (row["name"], character))
    tx.execute("UPDATE eote_sheets SET species=?,career=?,specialisations=?,wound_threshold=?,wounds=?,"
               "strain_threshold=?,strain=?,soak_extra=?,ranged=?,melee=?,notes=? WHERE character_id=?",
               (*[row[k] for k in sheet.COLUMNS[1:]], character))


def wound_limit(row):
    return 2 * (row["wound_threshold"] or 0)


def edit(call, change):
    tx, character = call.tx, call.character
    form = change.data.get("form")
    if form == "weapon":
        return weapons.edit(call, change.fields)
    if form == "gear":
        from eotebot import gear
        return gear.edit(call, change.fields)
    if form == "adjust_credits":
        if not (foundation.draft(tx, character) or {}).get("applied"):
            return refuse("build_blocked")
        form, allowed = "funds", ("credits",)
    else:
        form, allowed = sheet.score_box().resolve(form, sheet.forms())
    row = sheet.sheet(tx, character)
    numbers = sheet.scores(tx, character)
    if form == "funds" and row["variant"] != "eote":
        return refuse("sheet_invalid")
    if row["variant"] == "minion":
        if not content().recovery:
            return refuse("recovery_missing")
        if form in ("tracks", "skill"):
            return refuse("sheet_invalid")
        if form == "minion":
            allowed = sheet.GROUP
            row["share"] = minions.share(row)
    if row["variant"] == "rival":
        if form == "tracks":
            return refuse("sheet_invalid")
        if form == "rival":
            allowed = sheet.TRACKS[:2]
    skill = None
    if not allowed or not change.fields:
        return refuse("sheet_invalid")
    if form == "skill":
        selected = change.fields[0].row
        skill = next((s for s in sheet.skills(tx, character).values() if s["skill_id"] == selected), None)
        if not skill:
            return refuse("sheet_select")
    lines, warnings = [], []
    for field in change.fields:
        key = field.key
        if key not in allowed or field.row != (skill["skill_id"] if skill else None):
            return refuse("sheet_invalid")
        if key in sheet.TEXT:
            try:
                value = text_edit(field, sheet.TEXT[key], verbatim=key == "notes")
            except InvalidEdit:
                return refuse("sheet_invalid")
            if key == "name" and not valid_name(value):
                return refuse("sheet_bad_name")
            if key in ("career", "species") and not value:
                if not row[key]:
                    continue
                return refuse("sheet_missing", fields=sheet.label(key))
        else:
            if change.data.get("form") == "adjust_credits":
                limits = Bounds(0, row["credits"])
            elif key == "rank":
                limits = sheet.rank_bounds(row, foundation.draft(tx, character))
            else:
                limits = sheet.bounds(key, creating=not row["finished"] and row["variant"] == "eote")
            label = sheet.edit_label(key)
            try:
                value = counter_edit(field, limits, numbers.get(key[6:]) if key.startswith("score:") else None,
                                     absolute=True, warnings=warnings, label=label)
            except InvalidEdit:
                return refuse("sheet_bounds", field=label, low=limits.low, high=limits.high)
        dest, column = (numbers, key[6:]) if key.startswith("score:") else (skill or row, key)
        if value != dest.get(column):
            lines.append(Line(key, dest.get(column), value, row=field.row))
            dest[column] = value
    if form == "minion":
        if not row["share"]:
            return refuse("sheet_invalid")
        row["wound_threshold"] = row["members"] * row["share"]
    if row["wounds"] > wound_limit(row):
        return refuse("sheet_wounds", high=wound_limit(row))
    if issue := warning(call, warnings):
        return issue
    if lines:
        if skill:
            tx.execute("UPDATE eote_skills SET rank=?,career_skill=? WHERE character_id=? AND skill_id=?",
                       (skill["rank"], skill["career_skill"], character, skill["skill_id"]))
        elif form == "funds":
            tx.execute("UPDATE eote_sheets SET earned=?,experience=?,credits=? WHERE character_id=?",
                       (*[row[k] for k in sheet.FUNDS], character))
        elif form == "scores":
            save_scores(tx, character, numbers)
        else:
            save_details(tx, character, row)
            if form == "minion":
                tx.execute("UPDATE eote_sheets SET members=? WHERE character_id=?", (row["members"], character))
        revise(tx, character)
        call.journal.event("edit", character, lines=tuple(lines))
    return sheet_done(character)


def make_change(call, change):
    tx, character = call.tx, call.character
    from eotebot import advancement
    if change.kind == "award":
        return advancement.award(call, change.data)
    if change.kind == "counts":
        from eotebot import destiny
        return destiny.change(call, change.data)
    if change.kind == "gm":
        return adjust(call, change.data)
    if not character or call.authority != "owner" or change.target != character:
        return refuse("sheet_owner")
    if change.kind == "step":
        return creation_changes.make(call, change)
    draft = foundation.draft(tx, character)
    if draft is not None:
        from eotebot.gear import WEAR
        section = change.data.get("section")
        allowed = (change.data.get("form") in ("skill", "gear", "weapon", "adjust_credits") if change.kind == "edit" else
                   (section in ("skills", "gear", "advancement", "talents", "trees", "weapons") and
                    change.kind in (*WEAR, "train", "remove", "pay", "take", "raise_stat", "specialise", "talent",
                                    "box", "place", "mark")))
        if not draft.get("applied") or not allowed:
            return refuse("build_blocked")
        result = section_change(call, change)
        if change.kind == "raise_stat" and result.status == "done":
            result = replace(result, detail=Msg("build_raised"))
        return creation_changes.section_result(call, result)
    return section_change(call, change)


def section_change(call, change):
    from eotebot import advancement, gear
    tx, character = call.tx, call.character
    from eotebot import rest
    if change.kind in rest.BUTTONS:
        return rest.change(call, change.kind)
    if change.kind == "edit":
        return edit(call, change)
    section = change.data.get("section")
    if section == "gear":
        return gear.change(call, change)
    if section == "weapons" and change.kind in ("pay", "take"):
        return weapons.change(call, change)
    if section in ("advancement", "talents", "trees") or change.kind == "train":
        return advancement.change(call, change)
    if change.kind == "remove" and section in ("weapons", "injuries"):
        return weapons.remove(call, change)
    if change.data.get("section") != "skills":
        return refuse("sheet_invalid")
    taken = sheet.skills(tx, character)
    if change.kind == "take" and change.data.get("list") == "skills":
        code = change.data.get("entry")
        if code not in content().skills:
            return refuse("sheet_select")
        if code in taken:
            return refuse("sheet_known")
        number = tx.execute("INSERT INTO eote_skills(character_id,code) VALUES(?,?)", (character, code)).lastrowid
        call.journal.event("take", character, lines=(Line("skill", None, code, row=number),))
    elif change.kind == "remove":
        number = change.data.get("row")
        code = next((k for k, s in taken.items() if s["skill_id"] == number), None)
        if not code:
            return refuse("sheet_select")
        if taken[code]["rank"] > 0 and not call.confirmed:
            text = render("skill_remove", name=content().skills[code]["label"], rank=taken[code]["rank"])
            return advancement.preview(sheet.sheet(tx, character), text)
        tx.execute("DELETE FROM eote_skills WHERE character_id=? AND skill_id=?", (character, number))
        call.journal.event("remove", character, lines=(Line("skill", code, None, row=number),
                           *(Line(k, taken[code][k], None, row=number) for k in sheet.SKILL)))
    else:
        return refuse("sheet_invalid")
    revise(tx, character)
    return sheet_done(character)


def tell(tx, result, viewer, place):
    if (lines := direct_message(result, place)) is not None:
        return lines
    events = result.events if isinstance(result, Outcome) else result
    if lines := tuple(creation_changes.receipts(tx, events, place)):
        return lines
    if lines := tuple(signed.notices(tx, "cast_signature", events=events)):
        return lines
    return (Msg("sheet_saved"),) if place == "private" else ()


def write_track(call, field, value):
    if field not in ("wounds", "strain", "experience", "credits"):
        raise ValueError("Unknown track")
    call.tx.execute(f"UPDATE eote_sheets SET {field}=? WHERE character_id=?", (value, call.character))
    revise(call.tx, call.character)


def adjust(call, data):
    from eotebot.destiny import valid_reason

    field, amount, reason = data["field"], data["amount"], data["reason"]
    if field not in ("wounds", "strain", "experience", "credits") or type(amount) is not int or not amount:
        return refuse("cast_amount")
    if not valid_reason(reason):
        return refuse("dest_reason")
    row = sheet.sheet(call.tx, call.character)
    old = row[field]
    new = old + amount
    high = wound_limit(row) if field == "wounds" else sheet.bounds(field).high
    if not 0 <= new <= high:
        return refuse("sheet_bounds", field=sheet.label(field), low=0, high=high)
    row[field] = new
    body = render("cast_adjust", owner=row["owner"], name=escape_typed(row["name"]), field=sheet.label(field),
                  old=old, new=new, reason=escape_typed(reason))
    text = body if field in sheet.FUNDS else "\n".join((body, *sheet.warnings(row)))
    if not call.confirmed:
        return Outcome("needs", need=Need(("cast",), text, {"revision": row["revision"]}))
    write_track(call, field, new)
    call.journal.event("adjust", call.character, lines=(Line(field, old, new), signed.notice(text)))
    return signed.delivered(call, pings.recipients(call.actor, tx=call.tx, changed=(call.character,)))


def release_hold(hold, now, tx, campaign, event):
    from engine.table import counts

    before = counts.current(tx, campaign)
    counts.append(tx, campaign, "host", now, "release", hold.actor, before, before.release(hold))


def retire(n, now, tx, item, deleting):
    from dataclasses import replace
    from functools import partial
    from engine.table import housekeeping, results
    from eotebot import healing, hits

    number = item.details.get("number")
    if item.kind == "healing":
        return housekeeping.retire_reading(tx, n, item, Msg("retire_healing", number=number),
                                           finish=partial(healing.close_retired, n, item))
    if item.kind != "fight":
        return
    test = results.recorded_test(tx, item.record)
    parts = hits.opened(tx, test, now)
    if hits.decision_sheet(test, 1) != n:
        # The target owns damage and injuries. Only the purchase belongs to the shooter.
        if 0 in parts:
            purchase = replace(item, kind="fight_buy")
            return housekeeping.retire_reading(tx, n, purchase, Msg("retire_buyer", number=number),
                                               parts=tuple(parts))
        return housekeeping.Closure(f"other:{test.id}:{test.version}:{tuple(parts)}",
                                    Msg("retire_target", number=number), stays=True)
    names = [Msg("retire_part_hit" if p == 1 else "retire_part_injury", part=p)
             for p in parts if p]
    if 0 in parts:
        names.append(Msg("retire_part_buy"))
    label = Msg("retire_fight", number=number, choices=tuple(names))
    return housekeeping.retire_reading(tx, n, item, label, parts=tuple(parts))


def housekeeping(tx, n, old, new, campaign, now=None, *, apply=False, revisions=None):
    """Pool signers stay with their past actions. A held point needs its original spender."""
    from engine.table import counts
    from engine.table.housekeeping import Policy

    if revisions:
        before, after = revisions
        tx.execute("UPDATE eote_creation SET revision=? WHERE character_id=? AND revision=?", (after, n, before))
        return
    if apply:
        return
    from functools import partial
    from engine.table.recovery import Item, NEVER

    from eotebot import hits

    holds = counts.current(tx, campaign).holds if campaign else ()
    from eotebot import encounters
    return Policy(retire=partial(retire, n, now), retirement_work=creation_changes.retirement_work,
                  blockers=tuple(hits.blockers(tx, n, now)) + tuple(encounters.offers(tx, n)) + tuple(
        Item("destiny", campaign, NEVER, "owner" if h.actor == old else "gm",
             "/destiny withdraw" + (f" sheet:{n}" if h.character else ""), "give_hold",
             f"Destiny reservation by <@{h.actor}> (released)", partial(release_hold, h, now),
             settler_id=h.actor if h.character else None)
        for h in holds if h.character == n or h.actor == old))
