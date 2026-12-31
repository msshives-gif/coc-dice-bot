"""Sheet lifecycle and atomic form edits. Only the caller owns the transaction."""
from __future__ import annotations

import json
from dataclasses import replace

from engine.table import shown_ids
from engine.storage import campaigns
from engine.table import audience
from engine.table.campaigns import Membership
from engine.table.roster import cast_delete_refusal
from engine.table.changes import InvalidEdit, copy_name, counter_edit, edit_value, text_edit, valid_name
from engine.table.contracts import Bounds, Edit
from engine.table.journal import Line
from engine.table.outcomes import direct_message, finish_refusal, refuse, sheet_deleted, sheet_done
from engine.table.records import Need, Outcome, Viewer
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot.content import content
from imbot import extended, superiority
from imbot import card_profiles, cast, corruption, corruption_changes, creation, creation_changes, standing_changes, standing_data
from imbot.payments import other_use, revise, save
from imbot.sheet import (
    COLUMNS, DETAILS, FACTS, POINTS, SPECIAL, balance, creation_state, derived, fact_text, missing_scores, name_of,
    read_values, skill_keys, special_label, special_receipt, stat_keys, wound_facts,
)
from imbot.subjects import find_name, specialisation
from imbot.talent_content import valid_topic
from imbot import attack_text, combatants, experience, gear_changes, talent_changes, talents, wound_changes, wound_text, xp_sheet


WOUNDS_CAP = 10**6  # what a Wounds edit may hold while the maximum cannot be worked out


def start_sheet(call, name, variant):
    if valid_name(name) and variant == combatants.VARIANT and isinstance(call.action.data.get("values"), dict):
        return combatants.start(call, name, call.action.data["values"])
    if not valid_name(name) or variant != "im":
        return refuse("sheet_invalid_name")
    fate = content().starting_fate  # pp. 88, 108
    call.tx.execute("INSERT INTO im_sheets(character_id,fate_total,fate_now) VALUES (?,?,?)",
                    (call.character, fate, fate))
    if raw := (call.action.data.get("values") or {}).get("pdf"):
        from imbot import character_pdf
        return character_pdf.draft(call, raw)
    if (call.action.data.get("values") or {}).get("guided"):
        call.tx.execute("INSERT INTO im_creation(character_id) VALUES(?)", (call.character,))
    return sheet_done(call.character)


def finish_sheet(call):
    if why := creation.busy(call.tx, call.character):
        return Outcome("refused", why)
    state = creation_state(call.tx, call.character)
    if refusal := finish_refusal(not state.next, "sheet_ready"):
        return refusal
    if state.need and not call.confirmed:
        return Outcome("needs", need=state.need)
    call.tx.execute("UPDATE im_sheets SET finished=1 WHERE character_id=?", (call.character,))
    standing_data.seed(call.tx, call.character, content())
    revise(call.tx, call.character)
    call.journal.event("finish", call.character, lines=(Line("finished", 0, 1),))
    return sheet_done(call.character)


def copy_sheet(call, source, target):
    name = copy_name(call.tx, target)
    if name is None:
        return refuse("sheet_invalid_name")
    if why := corruption.busy(call.tx, source):
        return Outcome("refused", why)
    card = combatants.card(call.tx, source) is not None
    for table, fields in (("im_sheets", "finished,"+",".join(COLUMNS)),
                          ("im_xp_log", ",".join(xp_sheet.LOG)),
                          ("im_standing_seed", "unresolved"),
                          *((k, v.replace(" ", ",")) for k, v in creation.TABLES.items()),
                          ("im_characteristics", "short_name,score"), ("im_skills", "name,advances"),
                          ("im_combatants", ",".join(combatants.FIELDS))):
        call.tx.execute(f"INSERT INTO {table}(character_id,{fields}) "
                        f"SELECT ?,{fields} FROM {table} WHERE character_id=?", (target, source))
    call.tx.execute("UPDATE im_details SET value=? WHERE character_id=? AND section='story' AND field='name'",
                    (name, target))
    if creation.draft_problem(call.tx, source):
        # A copy must not turn a stopped draft into a fresh, writable guided one.
        call.tx.execute("UPDATE im_creation SET guided_revision=-1 WHERE character_id=?", (target,))
    else:
        creation_changes.stamp(call.tx, target)
    if card:
        call.tx.execute("INSERT INTO im_card_scores SELECT ?,subject,score FROM im_card_scores WHERE character_id=?",
                        (target, source))
        combatants.record_place(call.tx, target, call.actor, call.channel, copied=True)
        # A copied card is a fresh one of the same kind, offered as a target where the copy was made.
        call.tx.execute("UPDATE im_combatants SET channel=? WHERE character_id=?", (call.channel, target))
        call.tx.execute("UPDATE im_sheets SET wounds=0 WHERE character_id=?", (target,))
    rows = {}
    for table, key, fields in (("im_specialisations", "specialisation_id", "skill,name,subject,advances"),
                               ("im_talents", "talent_id", ",".join(talents.FIELDS)),
                               ("im_standing", "standing_id", ",".join(standing_data.COLUMNS)),
                               ("im_afflictions", "affliction_id", "kind,name,summary,extra"),
                               ("im_critical_wounds", "critical_id", "location,severity,entry,treated,event_id,note"),
                               ("im_conditions", "condition_id", "name,grade,source,until,load"),
                               ("im_weapons", "weapon_id", "entry,name,type,skill,specialisation,damage,bonus,range,"
                                "magazine,loaded,spares,quantity,ammunition,traits,qualities,modifications,"
                                "encumbrance,powered,rolled,note"),
                               ("im_armour", "armour_id", "entry,name,type,areas,armour,worn_encumbrance,"
                                "carried_encumbrance,traits,qualities,rend,protection,overload,worn,outer,powered,collapsed,note"),
                               ("im_gear", "gear_id", "entry,name,quantity,encumbrance,adds,worn,note")):
        mapping = rows[table] = {}
        if card and table in ("im_critical_wounds", "im_conditions"):
            continue
        marks = ",".join("?" * (fields.count(",") + 2))
        for old, *values in call.tx.execute(f"SELECT {key},{fields} FROM {table} WHERE character_id=? "
                                            f"ORDER BY {key}", (source,)).fetchall():
            if table == "im_talents" and values[-1] is not None:
                values[-1] = mapping[values[-1]]
            if table == "im_conditions":  # name the copy's own Critical Wounds
                values[2] = wound_changes.renumber(values[2], rows["im_critical_wounds"])
            mapping[old] = call.tx.execute(f"INSERT INTO {table}(character_id,{fields}) VALUES ({marks})",
                                           (target, *values)).lastrowid
    if card:
        for old, new in rows["im_weapons"].items():
            call.tx.execute("INSERT INTO im_card_weapons SELECT ?,?,score FROM im_card_weapons WHERE weapon_id=?",
                            (new, target, old))
            call.tx.execute("INSERT INTO im_card_magazines SELECT ?,?,capacity,capacity,manual "
                            "FROM im_card_magazines WHERE weapon_id=?", (new, target, old))
    elif creation.draft_problem(call.tx, source) is None:
        track = corruption.read(call.tx, source)
        if track.total or track.owed or track.takings or track.entries:
            for key, pair in track.takings.items():
                if key.startswith("pair:"):
                    for entry in pair.get("rows", ()):
                        entry["row"] = rows["im_afflictions"].get(entry["row"])
            track.save(call.tx, target)
    return sheet_done(target, rows=rows)


def delete_refusal(tx, character):
    return cast_delete_refusal(tx, character, key="camp_delete")


def forget_sheet(call, character):
    if reason := delete_refusal(call.tx, character):
        return Outcome("refused", reason)
    # Deleting the identity cascades to every game table. The journal survives.
    name, = call.tx.execute("SELECT name FROM characters WHERE character_id=?", (character,)).fetchone()
    return sheet_deleted(name, "sheet_deleted", id=character)


class MissingRow(LookupError):
    pass


def _special(call, fields, remove=None, *, paid=False):
    """Add, edit or remove a specialisation row: the section's form, bound to its row, or its Remove."""
    tx, character = call.tx, call.character
    rows = {e.row for e in fields.values()}
    if len(rows) > 1:
        raise InvalidEdit("specialisation")
    row = remove or next(iter(rows), None)
    existing = {rid: tuple(values) for rid, *values in tx.execute(
        "SELECT specialisation_id,skill,name,subject,advances FROM im_specialisations "
        "WHERE character_id=?", (character,))}
    if row is not None and row not in existing:
        raise MissingRow(row)
    old = existing.get(row, (None,)*4)
    if row and not paid and xp_sheet.protected(tx, character, xp_sheet.special_key(*old[:3])):
        raise InvalidEdit("xp_protected")
    if remove:
        tx.execute("DELETE FROM im_specialisations WHERE specialisation_id=?", (row,))
        new = (None,)*4
    else:
        values = dict(zip(SPECIAL, old))
        for k in SPECIAL:
            if k in fields:
                values[k] = (counter_edit(fields[k], Bounds(0, 4), values[k] or 0) if k == "advances"
                             else text_edit(fields[k], 32))
                if k in ("specialisation", "subject") and ":" in values[k]:
                    raise InvalidEdit("subject_colon")
        parent = find_name(content().skills, values["skill"] or "")
        name, subject = values["specialisation"], values["subject"] or ""
        if subject == "-":
            subject = ""
        if subject and not valid_topic(subject):
            raise InvalidEdit("subject")
        if not parent or not name:
            raise InvalidEdit("skill" if not parent else "specialisation")
        spec = specialisation(content().skills[parent], name)
        if spec:
            name = spec["name"]
            if spec["subject"] != bool(subject):
                raise InvalidEdit("subject_required" if spec["subject"] else "subject_unwanted")
        new = (parent, name, subject, values["advances"] or 0)
        identity = tuple(s.casefold() for s in new[:3])
        if any(rid != row and tuple(s.casefold() for s in v[:3]) == identity for rid, v in existing.items()):
            raise InvalidEdit("duplicate")
        if row:
            tx.execute("UPDATE im_specialisations SET skill=?,name=?,subject=?,advances=? "
                       "WHERE specialisation_id=?", (*new, row))
        else:
            row = tx.execute("INSERT INTO im_specialisations(character_id,skill,name,subject,advances) "
                             "VALUES (?,?,?,?,?)", (character, *new)).lastrowid
    if not paid and old[3] and (not new[3] or old[:3] != new[:3]):
        if why := experience.dependency(call, *old[:2]):
            raise InvalidEdit(why)
    return [Line(k, a, b, row=row) for k, a, b in zip(SPECIAL, old, new) if a != b]


def _correct(call, fields, *, paid=False, warnings=None):
    tx, character = call.tx, call.character
    items = read_values(tx, character, tuple(fields), Viewer(call.actor, character), "private", "edit")
    values = {v.key: v for v in items.items if v.row is None}
    changes = []
    points = balance(tx, character)
    requested = dict(zip(POINTS, points))
    track = None
    for key, edit in fields.items():
        if edit.row is not None:
            raise InvalidEdit(key)
        if key in POINTS:
            # Correct the pools together. This edit may also raise the current maximum.
            requested[key] = counter_edit(edit, Bounds(0, 2**63-1), values[key].now)
            continue
        if key in DETAILS:
            new = text_edit(edit, 400 if key in ("talents", "notes") else 70)
            if key == "name":
                if not valid_name(new):
                    raise InvalidEdit(key)
                tx.execute("UPDATE characters SET name=? WHERE character_id=?", (new, character))
            else:
                if key == "dominant_hand":
                    new = new.lower()
                    if new not in ("left", "right", ""):
                        raise InvalidEdit(key)
                tx.execute(f"UPDATE im_sheets SET {key}=? WHERE character_id=?", (new, character))
        elif key == "wounds":
            # p. 214: Wounds never pass the maximum.
            # A score earlier in this correction can already have changed the maximum.
            highest = derived(tx, character)["maximum"]
            new = counter_edit(edit, Bounds(0, WOUNDS_CAP if highest is None else highest), values[key].now)
            tx.execute("UPDATE im_sheets SET wounds=? WHERE character_id=?", (new, character))
        elif key in stat_keys() or key in skill_keys():
            stat = key.startswith("stat:")
            new = edit_value(edit, values[key], warnings=warnings, label=key.partition(":")[2])
            if values[key].now != new and corruption.threshold_field(key):
                if why := corruption.busy(tx, character):
                    raise InvalidEdit(why)
                if track is None and not tx.execute("SELECT 1 FROM im_creation WHERE character_id=? AND handed=0",
                                                    (character,)).fetchone():
                    track = corruption.read(tx, character)
            if not paid and values[key].now != new and xp_sheet.protected(tx, character, key):
                raise InvalidEdit("xp_protected")
            table = "im_characteristics" if stat else "im_skills"
            name = key.split(":", 1)[1]
            if not paid and not stat and values[key].now and not new:
                if why := experience.dependency(call, name):
                    raise InvalidEdit(why)
            column = "short_name" if stat else "name"
            tx.execute(f"DELETE FROM {table} WHERE character_id=? AND {column}=?", (character, name))
            if new is not None:
                tx.execute(f"INSERT INTO {table} VALUES (?,?,?)", (character, name, new))
        else:
            raise InvalidEdit(key)
        if values[key].now != new:
            changes.append(Line(key, values[key].now, new, edit.value))
    if track and track.total:
        track.limits = corruption.limits(tx, character)
        track.save(tx, character)
    corrected = points.correct(*(requested[k] for k in POINTS))
    if corrected != points:
        save(tx, character, corrected)
    for key, a, b in zip(POINTS, points, corrected):
        if a != b or requested[key] != b:
            changes.append(Line(key, a, b, requested[key]))
    return changes


def _effects(call, fields):
    """The same consequences for manual corrections, advances and refunds."""
    lines = []
    roles = content().wound_scores
    if any(k == "wounds" or (k.startswith("stat:") and k[5:] in roles.values()) for k in fields):
        wounds, _, count, facts = wound_facts(call.tx, call.character)
        if wounds or count:
            lines.extend(facts)
    if {f"stat:{roles['strength']}", f"stat:{roles['toughness']}"} & fields.keys():
        lines.extend(gear_changes.settle(call))  # the encumbrance limit moves with them (p. 122)
    return lines


def _experience(call, change):
    if call.authority != "owner":
        return Outcome("refused", Msg("xp_owner"))
    if combatants.card(call.tx, call.character):
        return Outcome("refused", Msg("xp_card"))
    if change.kind == "xp_award":
        if why := cast.ask_gm(call.tx, call.character, "award"):
            return Outcome("refused", why)
    if change.kind == "refund" and (cid := xp_sheet.gm_award(call.tx, call.character, change.data.get("row"))):
        if why := cast.refund_hint(cast.ask_gm(call.tx, call.character, "refund"), cid):
            return Outcome("refused", why)
    if change.kind in ("xp_award", "xp_manual"):
        move = experience.entry(call, change.data.get("amount"), change.reason, manual=change.kind == "xp_manual")
    elif change.kind == "refund":
        move = experience.refund(call, change.data.get("row"))
    elif change.kind == "take" or change.data.get("form") == xp_sheet.TALENT_FORM:
        return talent_changes.buy(call, change)
    else:
        move = experience.spend(call, change.fields)
    if isinstance(move, Outcome):
        return move
    return apply_move(call, move)


def apply_move(call, move):
    if move.target in ("", "manual"):
        return experience.record(call, move)
    if move.target.startswith("talent:"):  # only a refund: a purchase applies its taking itself
        lines = talent_changes.give_back(call, move.refund_of)
        if isinstance(lines, Outcome):
            return lines
        return experience.record(call, move, lines)

    # Apply the exact change that was priced, using the same writers as the ordinary forms.
    if move.target.startswith("spec:"):
        if move.current is None:
            lines = _special(call, {}, move.row, paid=True)
        else:
            values = (*move.target.split(":")[1:], move.current)
            fields = {k: Edit(k, "set", v, move.row) for k, v in zip(SPECIAL, values)}
            lines = _special(call, fields, paid=True)
    else:
        fields = {move.target: Edit(move.target, "set", move.current or 0)}
        lines = _correct(call, fields, paid=True)
        if move.current is None:  # refunding the very first advance on an absent skill
            call.tx.execute("DELETE FROM im_skills WHERE character_id=? AND name=?",
                            (call.character, move.target.split(":", 1)[1]))
        lines.extend(_effects(call, fields))
    return experience.record(call, move, lines)


def _gm_change(call, change):
    """One quote and receipt. The runner rolls back every sheet on any refusal."""
    if call.authority not in audience.gm_roles() or change.fields:
        return Outcome("refused", Msg("cast_gm"))
    operation = change.data["operation"]
    if operation == "extended":
        return extended.change(call, change.data)
    if operation == "superiority":
        return superiority.change(call, change.data)
    if operation == "standing_mission":
        if problem := standing_changes.check_mission(call, change.data["mission"]):
            return problem
    name = campaigns.record(call.tx, call.campaign)[1]
    heading = render("cast_question", name=escape_markdown(name), id=call.campaign)
    terms, shown = [heading], {}
    changed, invited = [], []
    for permit in call.journal.scope.required:
        number = permit.character
        # Keep the original scoped journal. Only the existing single-sheet writer's subject changes.
        one = replace(call, action=replace(call.action, character=number))
        label, revision, owner = call.tx.execute("SELECT name,revision,owner FROM characters WHERE character_id=?",
                                                 (number,)).fetchone()
        sheet = render("cast_sheet", name=escape_markdown(label), sheet=number)
        if why := creation.busy(call.tx, number):
            result = Outcome("refused", why)
        elif operation == "standing":
            result = standing_changes.edit(one, change, gm=True)
        elif operation == "standing_mission":
            result = standing_changes.mission(one, change.data["mission"])
        elif operation == "session":
            result = talent_changes.start_session(one)
        elif operation == "xp_award":
            if not change.reason.strip():
                return Outcome("refused", Msg("cast_reason"))
            result = experience.entry(one, change.data["amount"], change.reason, manual=False)
        elif operation == "refund":
            entry, cid = cast.latest_award(call.tx, number)
            if entry is None or cid is None:
                return Outcome("refused", Msg("cast_no_award", sheet=sheet))
            if cid != call.campaign:
                return Outcome("refused", Msg("cast_blocked", sheet=sheet, why=Msg("cast_other_award", id=cid)))
            result = experience.refund(one, entry)
        elif operation == "corruption":
            before = corruption.read(call.tx, number)
            result = corruption_changes.make(one, change.data)
            if result.status == "done":
                after = corruption.read(call.tx, number)
                if before.total != after.total or before.entries != after.entries:
                    changed.append(number)
                if ((before.pending, before.due, before.test) != (after.pending, after.due, after.test)
                        and any(corruption_changes.options(after))):
                    invited.append(number)
        elif operation == "fumble":
            return wound_changes.fumble(one)
        else:
            result = wound_changes.make(one, replace(change, kind=operation))
        if isinstance(result, experience.Move):
            result = apply_move(one, result)
        if result.status == "refused":
            why = result.why
            if isinstance(why, Msg) and why.code == "xp_committed":
                why = render("cast_spent", **why.params)
            elif isinstance(why, Msg) and why.code == "wound_unknown":
                why = render("cast_scores", **why.params)
            return Outcome("refused", Msg("cast_blocked", sheet=sheet, why=why))
        if result.status == "needs":
            terms.append((sheet + " · " if operation in ("session", "heal", "standing", "standing_mission") else "") + result.need.text)
            shown[str(number)] = revision
            shown[f"seat:{number}"] = Membership(call.tx).membership_revision(call.campaign, owner)
            if operation == "refund":
                shown["entry"] = entry
    if shown:
        return Outcome("needs", need=Need(("cast",), "\n".join(terms), shown))
    return Outcome("done", notify=cast.changes(call, changed=changed, invited=invited))


def make_change(call, change):
    if change.kind == "gm":
        return _gm_change(call, change)
    if change.kind in ("recover", "ongoing") and call.character and not change.fields:
        from imbot import care  # care uses the sheet writers
        if why := creation.busy(call.tx, call.character):
            return Outcome("refused", why)
        result = (care.recover if change.kind == "recover" else care.ongoing)(call, change.data)
        return replace(result, notify=cast.changes(call)) if result.status == "done" else result
    if not call.character:
        return Outcome("refused", "unavailable")
    if change.kind == "step":
        return creation_changes.make(call, change, apply_move)
    if why := creation.busy(call.tx, call.character):
        return Outcome("refused", why)
    if change.kind == "extended" and not change.fields:
        return extended.change(call, change.data)
    if (change.kind in ("xp_award", "xp_manual", "refund") and not change.fields
            or change.kind == "take" and change.data.get("section") == xp_sheet.SECTION
            or change.kind == "edit" and change.data.get("form") in (xp_sheet.FORM, xp_sheet.TALENT_FORM)):
        return _experience(call, change)
    if change.kind == "fate_other" and combatants.card(call.tx, call.character):
        return Outcome("refused", Msg("npc_no_fate"))
    if change.kind == "session" and not change.fields:
        if call.authority != "owner":
            return Outcome("refused", "unavailable")
        if why := cast.ask_gm(call.tx, call.character, "session"):
            return Outcome("refused", why)
        return talent_changes.start_session(call)
    if change.kind == "corruption":
        return corruption_changes.make(call, change.data)
    if change.kind == "corr_burn":
        return corruption_changes.burn(call, change.data)
    if change.data.get("form") == "affliction" or change.data.get("section") == "afflictions":
        return corruption_changes.manual(call, change)
    if change.kind == "card" and not change.fields:
        if "profile" in change.data or "armament" in change.data:
            if not combatants.card(call.tx, call.character):
                return Outcome("refused", Msg("card_not_card"))
            line = card_profiles.edit(call, change.data)
            if isinstance(line, Outcome):
                return line
            revise(call.tx, call.character)
            call.journal.event("card", call.character, lines=(line,))
            done = sheet_done(call.character)
            return done if "manage" in change.data else cast.announced(call, done)
        return combatants.change(call, change.data)
    if change.kind == "reload" and combatants.card(call.tx, call.character):
        return Outcome("refused", Msg("npc_ammo"))
    if change.kind == "fate_other" and not change.fields:
        key = find_name(content().uses, str(change.data.get("use", "")))
        if not key:
            return Outcome("refused", Msg("fate_unknown"))
        return other_use(call, content().uses[key], change.data.get("source"))
    if change.kind == "remove" and change.data.get("section") == "special" and not change.fields:
        row = change.data.get("row")
        found = call.tx.execute("SELECT skill,name,subject,advances FROM im_specialisations WHERE character_id=? "
                                "AND specialisation_id=?", (call.character, row)).fetchone() if type(row) is int else None
        if found and xp_sheet.protected(call.tx, call.character, xp_sheet.special_key(*found[:3])):
            return Outcome("refused", Msg("xp_protected"))
        if found and found[3]:
            if why := experience.dependency(call, *found[:2]):
                return Outcome("refused", why)
        if found and not call.confirmed:
            return Outcome("needs", need=Need(("remove",), render("special_remove_ask", id=row, name=escape_markdown(
                special_label(*found[:3]))), {"row": row}))
        try:
            changes = _special(call, {}, row if type(row) is int and 0 < row < 2**63 else -1)
        except MissingRow:
            return Outcome("refused", Msg("special_missing"))
        revise(call.tx, call.character)
        call.journal.event("correct", call.character, reason=change.reason, lines=tuple(changes))
        return sheet_done(call.character)
    if (change.kind == "standing_checked" or change.kind == "edit" and change.data.get("form") == "standing"
            or change.kind == "remove" and change.data.get("section") == "standing"):
        return standing_changes.edit(call, change)
    if change.kind == "edit" or not change.fields:
        handled = talent_changes.make(call, change)
        if handled is not None:
            return handled
        handled = gear_changes.make(call, change)
        if handled is not None:
            return handled
        handled = wound_changes.make(call, change)
        if handled is not None:
            return handled
    fields = {e.key: e for e in change.fields}
    if change.kind not in ("edit", "correct") or not fields or len(fields) != len(change.fields):
        return Outcome("refused", Msg("sheet_invalid"))
    warnings = []
    try:
        if fields.keys() <= set(SPECIAL):
            changes = _special(call, fields)
        else:
            changes = _correct(call, fields, warnings=warnings)
    except MissingRow:
        return wound_changes.unsaved("special_missing")
    except InvalidEdit as exc:
        if isinstance(exc.args[0], Msg):
            return Outcome("refused", exc.args[0])
        key = str(exc)
        if key == "duplicate":
            return Outcome("refused", Msg("sheet_duplicate"))
        if key in ("subject_required", "subject_unwanted", "subject_colon", "xp_protected"):
            return Outcome("refused", Msg(key))
        label = name_of(call.tx, "value", key, call.character, Viewer(call.actor), "private")
        if key.startswith("stat:"):
            return Outcome("refused", Msg("score_range", name=label))
        if key == "advances":
            return Outcome("refused", Msg("special_advance_range"))
        if key.startswith("steps:"):
            return Outcome("refused", Msg("advance_range", name=label))
        if key == "wounds":
            highest = derived(call.tx, call.character)["maximum"]
            if highest is None:  # the maximum cannot be worked out, so only the storage cap applies
                return Outcome("refused", Msg("wounds_range_blank", high=WOUNDS_CAP,
                                              which=missing_scores(call.tx, call.character,
                                                                   ("strength", "toughness", "willpower"))))
            return Outcome("refused", Msg("wounds_range", high=highest))
        return Outcome("refused", Msg("sheet_field", name=label or render("sheets_value")))
    if warnings and call.action.kind != "start":
        from engine.table.exceptions_log import warning
        if issue := warning(call, warnings):
            return issue
    if changes:
        changes.extend(_effects(call, fields))
        if (content().care and any(l.key == "at_maximum" for l in changes)
                and any(l.key == "wounds" and l.new > l.old for l in changes)):
            changes.append(Line("maximum_check", None, 1))
        revise(call.tx, call.character)
        call.journal.event("correct", call.character, reason=change.reason, lines=tuple(changes))
    rows = {line.row for line in changes if line.row} if fields.keys() <= set(SPECIAL) else ()
    # A specialisation's section returns to the row just saved.
    return Outcome("done", redraw=(f"sheet:{call.character}", *(f"row:{row}" for row in rows)))


def payment_text(pays):
    effect = pays["effect"] if pays["also"] else render("effect_"+pays["effect"])
    return render("paid_"+pays["source"], effect=effect)


def tell(tx, result, viewer, place):
    """Keep Fate and sheet details private when projecting events into the channel."""
    if (message := direct_message(result, place)) is not None:
        return message
    events = result.events if isinstance(result, Outcome) else result
    public = place == "channel"
    if public and len(events) > 1:
        # A guided purchase can journal XP, talent and load changes in the same action.
        # Only its creation dice go to the channel, even on replay after handoff.
        creation_events = [event for event in events if tx.execute(
            "SELECT 1 FROM events WHERE event_id=? AND kind='creation' AND actor=?", (event, viewer.user)).fetchone()]
        if creation_events:
            events = creation_events
    rows = [row for event in events if (row := tx.execute(
        "SELECT character_id,kind,lines,pays,authority,campaign_id,created_at FROM events WHERE event_id=? AND actor=?",
        (event, viewer.user)).fetchone())]
    refs = shown_ids.shown_many(tx, (line["new"] for row in rows
                                     if row[1] == "card_answer" or row[1].startswith("attack")
                                     for line in json.loads(row[2]) if line["key"] in ("attack", "answer", "fumble_of")))
    output = []
    for owner, kind, raw, payment, role, cid, when in rows:
        if kind in ("outside", "outside_seen"):
            continue
        if public and kind in wound_changes.EVENTS and not combatants.may_see_numbers(tx, owner, viewer, place):
            output.extend(attack_text.public_event(tx, kind, owner, json.loads(raw)))
            continue
        if kind == "extended" or role in audience.gm_roles() and (kind in cast.EVENTS.values() or kind in cast.DECISIONS):
            if public and kind == "card":  # sent separately to the linked place
                continue
            name = tx.execute("SELECT name FROM characters WHERE character_id=?", (owner,)).fetchone()
            # A private treatment receipt goes to the GM. Only the owner's history includes earlier sources.
            output.append(cast.notice(tx, (owner, name[0] if name else None, viewer.user, when, kind, raw, cid),
                                      public=public or kind == "treated", shown=refs))
            continue
        if kind == "standing":
            if not public:
                output.append(render("standing_signed", actor=viewer.user, when=when, sheet=owner))
                output.extend(standing_changes.tell(json.loads(raw)))
            continue
        if kind == "creation":
            output.extend(creation_changes.tell(tx, owner, json.loads(raw), public))
            continue
        if kind in ("xp_spend", "xp_refund") and public:
            # A talent bought in play: its table rolls are public, as when it is added on the Talents page.
            output.extend(talent_changes.tell(json.loads(raw), True))
        if not public and kind in ("xp_award", "xp_manual", "xp_spend", "xp_refund"):
            lines = json.loads(raw)
            output.append(lines[0]["asked"])
            output.extend(talent_changes.tell(lines, False))
            # A talent's Fate, in the words the Talents page uses for it.
            output.extend(render("sheet_changed", field=name_of(tx, "value", t["key"], owner, viewer, place), row="",
                                 value=t["new"]) for t in lines if t["key"] in POINTS)
            output.extend(fact_text(t["key"], t["new"], t["asked"]) for t in lines if t["key"] in FACTS)
            load = [t for t in lines if t["key"] in (*gear_changes.PUBLIC, "load")]
            if load:
                output.extend(gear_changes.tell_event(tx, owner, load))
            continue
        # The query above restricts the receipt to its actor.
        correction = kind == "correct" and isinstance(result, Outcome) and result.status == "replayed"
        if not combatants.may_see_numbers(tx, owner, viewer, place, own_correction=correction):
            output.extend(attack_text.public_event(tx, kind, owner, json.loads(raw)))
            continue
        if kind == "gear":
            output.extend(gear_changes.tell_event(tx, owner, json.loads(raw), public=public))
            continue
        if kind == "corruption":
            line = json.loads(raw)[0]
            output.append((line.get("asked") or render("corr_updated")) if public else line["new"])
            continue
        if kind in wound_changes.EVENTS:
            output.extend(wound_text.tell_event(tx, kind, owner, json.loads(raw), viewer, place))
            continue
        if kind in ("attack", "attack_back", "attack_declined", "attack_manual", "attack_fired", "attack_fumble", "card"):
            output.extend(attack_text.tell_event(tx, kind, owner, json.loads(raw), refs, viewer, place))
            continue
        if kind in ("talent", "session"):
            output.extend(talent_changes.tell(json.loads(raw), public))
        if public:
            # A score edit can move the load's conditions; the table sees those, not the edit.
            output.extend(gear_changes.tell_event(tx, owner, [line for line in json.loads(raw) if line["key"] in
                                                              (*gear_changes.PUBLIC, "load")], public=True))
            continue
        if payment:
            pays = json.loads(payment)
            output.append(payment_text(pays))
            if pays["also"]:
                output.append(pays["also"])
        changes = [line for line in json.loads(raw) if not line["key"].startswith("talent_")]
        loaded = [line for line in changes if line["key"] in (*gear_changes.PUBLIC, "load")]
        if loaded:
            output.extend(gear_changes.tell_event(tx, owner, loaded))
            changes = [line for line in changes if line not in loaded]
        changes, added = special_receipt(tx, owner, changes, output)
        if kind == "session":
            output.append(render("fate_refilled"))
        if kind in ("session", "correct") and any(
                item["key"] in ("fate_now", "fate_extra") and item["new"] > item["old"] for item in changes):
            output.append(render("fate_recent"))
        for row_id in {item["row"] for item in changes if item["row"]}:
            saved = tx.execute("SELECT skill,name FROM im_specialisations WHERE character_id=? AND specialisation_id=?",
                               (owner, row_id)).fetchone()
            if saved and not specialisation(content().skills[saved[0]], saved[1]):
                output.append(render("sheet_unlisted", row=row_id))
        for change in changes:
            key, value = change["key"], change["new"]
            if change["row"] in added:
                continue  # said whole above
            if key == "finished":
                output.append(render("sheet_finished"))
                continue
            if key in FACTS:
                output.append(fact_text(key, value, change["asked"]))
                continue
            name = name_of(tx, "value", key, owner, viewer, place)
            row_label = f" #{change['row']}" if change["row"] else ""
            if name and value in (None, ""):
                if change["old"] not in (None, ""):
                    output.append(render("sheet_cleared", field=name))
            elif name:
                output.append(render("sheet_changed", field=name, row=row_label, value=escape_markdown(str(value))))
            if key == "fate_now" and kind == "correct" and change["asked"] != value:
                output.append(render("fate_lowered", value=value))
            if key.startswith("stat:") and value and value > 60:
                output.append(render("sheet_high", fields=name))
    return tuple(output) or (() if public else (render("action_saved"),))


def housekeeping(tx, n, old, new, campaign, now=None, *, apply=False, revisions=None):
    from imbot.handover import check

    if revisions:
        before, after = revisions
        tx.execute("UPDATE im_creation SET guided_revision=? WHERE character_id=? AND handed=0 "
                   "AND guided_revision=? AND EXISTS (SELECT 1 FROM im_sheets WHERE character_id=? AND finished=0)",
                   (after, n, before, n))
    elif not apply:
        return check(tx, n, old, campaign, now, archiving=new is None)
