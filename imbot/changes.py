"""Sheet lifecycle and atomic form edits. Only the caller owns the transaction."""
from __future__ import annotations

import json
from dataclasses import replace

from engine.storage import campaigns
from engine.table import audience
from engine.table.campaigns import Membership
from engine.table.contracts import Edit
from engine.table.journal import Line
from engine.table.records import Made, Need, Outcome, Viewer
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot.content import content
from imbot import cast, creation, creation_changes, corruption, corruption_changes
from imbot.payments import balances, lines, other_use, revise, save
from imbot.sheet import (
    COLUMNS, DETAILS, FACTS, POINTS, SPECIAL, balance, creation_state, derived, fact_text, missing_scores, name_of,
    read_values, skill_keys, special_label, stat_keys, wound_facts,
)
from imbot.subjects import find_name, specialisation
from imbot.talent_content import valid_topic
from imbot import attack_text, combatants, experience, gear_changes, talent_changes, talents, wound_changes, wound_text, xp_sheet


WOUNDS_CAP = 10**6  # what a Wounds edit may hold while the maximum cannot be worked out


def _done(character):
    return Outcome("done", redraw=(f"sheet:{character}",))


def _name(text):
    return isinstance(text, str) and text.strip() and text.isprintable() and len(text) <= 70


def start_sheet(call, name, variant):
    if _name(name) and variant == combatants.VARIANT and isinstance(call.action.data.get("values"), dict):
        return combatants.start(call, name, call.action.data["values"])
    if not _name(name) or variant != "im":
        return Outcome("refused", Msg("sheet_invalid_name"))
    fate = content().starting_fate  # pp. 88, 108
    call.tx.execute("INSERT INTO im_sheets(character_id,fate_total,fate_now) VALUES (?,?,?)",
                    (call.character, fate, fate))
    if (call.action.data.get("values") or {}).get("guided"):
        call.tx.execute("INSERT INTO im_creation(character_id) VALUES(?)", (call.character,))
    return _done(call.character)


def finish_sheet(call):
    if why := creation.busy(call.tx, call.character):
        return Outcome("refused", why)
    state = creation_state(call.tx, call.character)
    if not state.next:
        return Outcome("refused", Msg("sheet_ready"))
    if state.need and not call.confirmed:
        return Outcome("needs", need=state.need)
    call.tx.execute("UPDATE im_sheets SET finished=1 WHERE character_id=?", (call.character,))
    revise(call.tx, call.character)
    call.journal.event("finish", call.character, lines=(Line("finished", 0, 1),))
    return _done(call.character)


def copy_sheet(call, source, target):
    name, = call.tx.execute("SELECT name FROM characters WHERE character_id=?", (target,)).fetchone()
    if not _name(name):
        return Outcome("refused", Msg("sheet_invalid_name"))
    card = combatants.card(call.tx, source) is not None
    for table, fields in (("im_sheets", "finished,"+",".join(COLUMNS)),
                          ("im_xp_log", ",".join(xp_sheet.LOG)),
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
        combatants.record_place(call.tx, target, call.actor, call.channel, copied=True)
        # A copied card is a fresh one of the same kind, offered as a target where the copy was made.
        call.tx.execute("UPDATE im_combatants SET channel=? WHERE character_id=?", (call.channel, target))
        call.tx.execute("UPDATE im_sheets SET wounds=0 WHERE character_id=?", (target,))
    rows = {}
    for table, key, fields in (("im_specialisations", "specialisation_id", "skill,name,subject,advances"),
                               ("im_talents", "talent_id", ",".join(talents.FIELDS)),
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
    if not card and creation.draft_problem(call.tx, source) is None:
        track = corruption.read(call.tx, source)
        if track.total or track.takings or track.test or track.pending or track.entries:
            track.test = None
            for key, pair in track.takings.items():
                if key.startswith("pair:"):
                    for entry in pair.get("rows", ()):
                        entry["row"] = rows["im_afflictions"].get(entry["row"])
            track.save(call.tx, target)
    return Outcome("done", made=Made(rows=rows), redraw=(f"sheet:{target}",))


def delete_refusal(tx, character):
    if camp := Membership(tx).playing_elsewhere(character, 0):
        return Msg("camp_delete", campaign=escape_markdown(camp.name), id=camp.id)


def forget_sheet(call, character):
    if reason := delete_refusal(call.tx, character):
        return Outcome("refused", reason)
    # Deleting the identity cascades to every game table. The journal survives.
    name, = call.tx.execute("SELECT name FROM characters WHERE character_id=?", (character,)).fetchone()
    return Outcome("done", redraw=("list",), detail=Msg("sheet_deleted", name=escape_markdown(name), id=character))


class InvalidEdit(ValueError):
    pass


def _number(edit, old, low, high, blank=0):
    if edit.op == "clear" or (edit.op == "set" and edit.value == ""):
        return blank
    raw = str(edit.value).strip()
    if not raw.isdecimal() or len(raw) > 19 or edit.op not in ("set", "add", "subtract"):
        raise InvalidEdit(edit.key)
    n = int(raw)
    if edit.op != "set":
        if old is None:
            raise InvalidEdit(edit.key)
        n = old + (n if edit.op == "add" else -n)
    if not low <= n <= high:
        raise InvalidEdit(edit.key)
    return n


def _text(edit, limit):
    if edit.op == "clear":
        return ""
    if edit.op != "set" or not isinstance(edit.value, str):
        raise InvalidEdit(edit.key)
    value = edit.value.strip()
    if len(value) > limit or not value.isprintable():
        raise InvalidEdit(edit.key)
    return value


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
                values[k] = (_number(fields[k], values[k] or 0, 0, 4) if k == "advances"
                             else _text(fields[k], 32))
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


def _correct(call, fields, *, paid=False):
    tx, character = call.tx, call.character
    items = read_values(tx, character, tuple(fields), Viewer(call.actor, character), "private", "edit")
    old = {v.key: v.now for v in items.items if v.row is None}
    changes = []
    points = balance(tx, character)
    requested = dict(zip(POINTS, points))
    track = None
    for key, edit in fields.items():
        if edit.row is not None:
            raise InvalidEdit(key)
        if key in POINTS:
            requested[key] = _number(edit, old[key], 0, 2**63-1)
            continue
        if key in DETAILS:
            new = _text(edit, 400 if key in ("talents", "notes") else 70)
            if key == "name":
                if not _name(new):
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
            highest = derived(tx, character)["maximum"]
            new = _number(edit, old[key], 0, WOUNDS_CAP if highest is None else highest)
            tx.execute("UPDATE im_sheets SET wounds=? WHERE character_id=?", (new, character))
        elif key in stat_keys() or key in skill_keys():
            stat = key.startswith("stat:")
            new = _number(edit, old[key], 1, 100, None) if stat else _number(edit, old[key], 0, 4)
            if old[key] != new and corruption.threshold_field(key):
                if why := corruption.busy(tx, character):
                    raise InvalidEdit(why)
                if track is None and not tx.execute("SELECT 1 FROM im_creation WHERE character_id=? AND handed=0",
                                                    (character,)).fetchone():
                    track = corruption.read(tx, character)
            if not paid and old[key] != new and xp_sheet.protected(tx, character, key):
                raise InvalidEdit("xp_protected")
            table = "im_characteristics" if stat else "im_skills"
            name = key.split(":", 1)[1]
            if not paid and not stat and old[key] and not new:
                if why := experience.dependency(call, name):
                    raise InvalidEdit(why)
            column = "short_name" if stat else "name"
            tx.execute(f"DELETE FROM {table} WHERE character_id=? AND {column}=?", (character, name))
            if new is not None:
                tx.execute(f"INSERT INTO {table} VALUES (?,?,?)", (character, name, new))
        else:
            raise InvalidEdit(key)
        if old[key] != new:
            changes.append(Line(key, old[key], new, edit.value))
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


def _session(call):
    # Core p. 220, R26. Both entry points use the same quote and reset.
    old = balance(call.tx, call.character)
    new = old.session()
    if not call.confirmed:
        shown = balances(old, new)
        question = render("fate_session", **shown)
        if call.authority == "owner":
            name, = call.tx.execute("SELECT name FROM characters WHERE character_id=?", (call.character,)).fetchone()
            question = render("cast_sheet", name=escape_markdown(name), sheet=call.character) + "\n" + question
        if any(talents.reset(r) == "session" for r in talents.rows(call.tx, call.character)):
            question += " " + render("talent_session")
        return Outcome("needs", need=Need(("session",), question, shown))
    save(call.tx, call.character, new)
    revise(call.tx, call.character)
    call.journal.event("session", call.character, lines=lines(old, new) + talent_changes.new_session(call))
    return _done(call.character)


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
    name = campaigns.record(call.tx, call.campaign)[1]
    heading = render("cast_question", name=escape_markdown(name), id=call.campaign)
    terms, shown = [heading], {}
    for permit in call.journal.scope.required:
        number = permit.character
        # Keep the original scoped journal. Only the existing single-sheet writer's subject changes.
        one = replace(call, action=replace(call.action, character=number))
        label, revision, owner = call.tx.execute("SELECT name,revision,owner FROM characters WHERE character_id=?",
                                                 (number,)).fetchone()
        sheet = render("cast_sheet", name=escape_markdown(label), sheet=number)
        if why := creation.busy(call.tx, number):
            result = Outcome("refused", why)
        elif operation == "session":
            result = _session(one)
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
            result = corruption_changes.make(one, change.data)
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
            terms.append((sheet + " · " if operation in ("session", "heal") else "") + result.need.text)
            shown[str(number)] = revision
            shown[f"seat:{number}"] = Membership(call.tx).membership_revision(call.campaign, owner)
            if operation == "refund":
                shown["entry"] = entry
    if shown:
        return Outcome("needs", need=Need(("cast",), "\n".join(terms), shown))
    return Outcome("done")


def make_change(call, change):
    if change.kind == "gm":
        return _gm_change(call, change)
    if change.kind in ("recover", "ongoing") and call.character and not change.fields:
        from imbot import care  # care uses the sheet writers
        if why := creation.busy(call.tx, call.character):
            return Outcome("refused", why)
        return (care.recover if change.kind == "recover" else care.ongoing)(call, change.data)
    if not call.character:
        return Outcome("refused", "unavailable")
    if change.kind == "step":
        return creation_changes.make(call, change, apply_move)
    if why := creation.busy(call.tx, call.character):
        return Outcome("refused", why)
    if (change.kind in ("xp_award", "xp_manual", "refund") and not change.fields
            or change.kind == "take" and change.data.get("section") == xp_sheet.SECTION
            or change.kind == "edit" and change.data.get("form") in (xp_sheet.FORM, xp_sheet.TALENT_FORM)):
        return _experience(call, change)
    if change.kind == "session" and not change.fields:
        if call.authority != "owner":
            return Outcome("refused", "unavailable")
        if why := cast.ask_gm(call.tx, call.character, "session"):
            return Outcome("refused", why)
        return _session(call)
    if change.kind == "corruption":
        return corruption_changes.make(call, change.data)
    if change.kind == "corr_burn":
        return corruption_changes.burn(call, change.data)
    if change.data.get("form") == "affliction" or change.data.get("section") == "afflictions":
        return corruption_changes.manual(call, change)
    if change.kind == "card" and not change.fields:
        return combatants.change(call, change.data)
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
        return _done(call.character)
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
    try:
        if fields.keys() <= set(SPECIAL):
            changes = _special(call, fields)
        else:
            changes = _correct(call, fields)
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
    """History lines. For the channel, only what the table sees, the same from a command or a button:
    wounds, Critical Wounds, conditions and Fumbles whole; of gear, reloads, table rolls and the load's
    conditions; of an edit, the load's conditions. Fate, sheets and the rest of an edit are the presser's.
    """
    if isinstance(result, Outcome) and result.status == "refused":
        return (result.why,) if isinstance(result.why, Msg) else ()
    if place == "private" and isinstance(result, Outcome) and isinstance(result.detail, Msg):
        return (result.detail,)
    events = result.events if isinstance(result, Outcome) else result
    public = place == "channel"
    if public and len(events) > 1:
        # A guided purchase can journal XP, talent and load changes in the same action.
        # Only its creation dice go to the channel, even on replay after handoff.
        creation_events = [event for event in events if tx.execute(
            "SELECT 1 FROM events WHERE event_id=? AND kind='creation' AND actor=?", (event, viewer.user)).fetchone()]
        if creation_events:
            events = creation_events
    output = []
    for event in events:
        row = tx.execute("SELECT character_id,kind,lines,pays,authority,campaign_id,created_at "
                         "FROM events WHERE event_id=? AND actor=?",
                         (event, viewer.user)).fetchone()
        if not row:
            continue
        owner, kind, raw, payment, role, cid, when = row
        if public and kind in wound_changes.EVENTS and not combatants.may_see_numbers(tx, owner, viewer, place):
            output.extend(attack_text.public_event(tx, kind, owner, json.loads(raw)))
            continue
        if role in audience.gm_roles() and (kind in cast.EVENTS.values() or kind in cast.DECISIONS):
            if public and kind == "card":  # sent separately to the linked place
                continue
            name = tx.execute("SELECT name FROM characters WHERE character_id=?", (owner,)).fetchone()
            # A private treatment receipt goes to the GM. Only the owner's history includes earlier sources.
            output.append(cast.notice(tx, (owner, name[0] if name else None, viewer.user, when, kind, raw, cid),
                                      public=public or kind == "treated"))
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
            output.extend(attack_text.tell_event(tx, kind, owner, json.loads(raw)))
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
        removed = {item["row"] for item in changes if item["key"] == "skill" and item["new"] is None}
        for row_id in removed:
            output.append(render("sheet_removed", row=row_id))
        added = {item["row"]: item for item in changes if item["key"] == "skill" and item["old"] is None and item["new"]}
        for row_id in added:
            new = {item["key"]: item["new"] for item in changes if item["row"] == row_id}
            output.append(render("sheet_added", row=row_id, advances=new.get("advances") or 0, name=escape_markdown(
                special_label(new["skill"], new.get("specialisation") or "", new.get("subject") or ""))))
        changes = [item for item in changes if item["row"] not in removed]
        edited = {item["row"] for item in changes if item["key"] in SPECIAL and item["row"] and item["row"] not in added}
        for row_id in edited:  # an edit of a specialisation reads as one sentence, as an addition does
            saved = tx.execute("SELECT skill,name,subject FROM im_specialisations WHERE character_id=? AND "
                               "specialisation_id=?", (owner, row_id)).fetchone()
            parts = [render("sheet_special_change", field=render("field_" + item["key"]),
                            old=escape_markdown(str(item["old"] if item["old"] not in (None, "") else "—")),
                            new=escape_markdown(str(item["new"] if item["new"] not in (None, "") else "—")))
                     for item in changes if item["row"] == row_id and item["key"] in SPECIAL]
            if saved:
                output.append(render("sheet_special_changed", row=row_id, name=escape_markdown(special_label(*saved)),
                                     changes=", ".join(parts)))
        changes = [item for item in changes if item["row"] not in edited or item["key"] not in SPECIAL]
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
