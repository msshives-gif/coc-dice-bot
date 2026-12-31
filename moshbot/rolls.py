"""One test per post. A required Panic throw adds a reading, leaving the original verdict intact."""
from dataclasses import replace
import hashlib

from engine.table import recovery, shown_ids
from engine.table import audience, contracts as c, results, standing
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import ReportReading, Throw
from engine.table.records import Display, Footer, Menu, Offer, Option, Outcome, Result, Rules, Subject, Version, option_values
from engine.text.i18n import render
from engine.text.post_text import escape_typed

from moshbot import accounts, attacks, cards, care, changes, contractors, crew, death, downtime, enemies, horrors, oxygen, rules, sheet, ships
from moshbot.content import content
from moshbot.roll_display import duration_text, describe, chain_lines

VERSION = 1


def rules_in_force(tx, campaign, character):
    # PSG 20 is the base rule. WOM 52's optional rule can replace this policy later.
    return Rules({"automatic_stress": True}, VERSION)

def check_options(tx=None, character=None):
    return (
        Option("advantage", render("roll_advantage"), "toggle", False),
        Option("disadvantage", render("roll_disadvantage"), "toggle", False),
        Option("skill", render("sheet_learn"), "text", None),
        Option("bonus", render("roll_bonus"), "number", None, range=(1, 999)),
        Option("reason", render("roll_reason"), "text", None),
    )

def suggest_subjects(tx, text, viewer, place, character, rules, purpose):
    values = sheet.scores(tx, character) if character else {}
    return tuple(c.Suggestion(k, name, values.get(k)) for k, name in content().scores.items()
                 if text.casefold() in f"{name} {k}".casefold())

def resolve_subject(call, text, character, number, purpose):
    if enemies.card(call.tx, character):
        return refuse("enemy_only")
    if why := ships.redirect(call.tx, character, call.actor, call.channel):
        return refuse(why.code, **why.params)
    if why := contractors.redirect(call.tx, character, call.actor, call.channel):
        return refuse(why.code, **why.params)
    if not character or number is not None or horrors.card(call.tx, character):
        return refuse("roll_sheet")
    row = sheet.sheet(call.tx, character)
    if not row["finished"]:
        return refuse("roll_draft")
    values = sheet.scores(call.tx, character)
    if note := sheet.repair(row, values):
        return refuse("roll_missing", note=note)
    if text == "panic":
        return Subject("panic", "panic", render("roll_panic"), row["stress"], {})
    data = content()
    if text == "rest":
        low = min(data.saves, key=values.get)
        return Subject("rest", "rest", render("roll_rest"), values[low], {"save": data.saves[low], "code": low})
    for code, name in data.scores.items():
        if text.strip().casefold() in (code, name.casefold()):
            kind = "save" if code in data.saves else "stat"
            return Subject(kind, code, render("roll_" + kind, score=name), values[code], {})
    return refuse("roll_unknown")

def unfinished(tx, character, channel):
    """A roll and its follow-ups stay in their original channel."""
    last = tx.execute("SELECT test_id FROM tests WHERE character_id=? AND channel=? AND visibility='public' "
                      "ORDER BY test_id DESC LIMIT 1", (character, str(channel))).fetchone()
    if last and outstanding(tx, results.recorded_test(tx, last[0])):
        return last[0]


def start_test(call, subject, options, contest, replaces):
    if subject.kind in ("ship", "enemy"):
        from moshbot import ship_checks
        return ship_checks.roll(call, subject, options)
    if subject.kind == "contractor":
        return contractors.roll(call, subject, options)
    if subject.kind == "horror":
        return horrors.roll(call, options)
    options = dict(options)
    secret = options.pop("concealed", False)
    question = options.pop("question", None)
    spend = options.pop("session_edge", False)
    if (contest is not None or replaces is not None or not call.character
            or (call.authority not in audience.gm_roles() if secret else call.authority != "owner")):
        return refuse("roll_sheet")
    subject = resolve_subject(call, subject.key, call.character, call.action.number, "check")
    if isinstance(subject, Outcome):
        return subject
    if secret and (subject.kind not in ("save", "stat") or question or spend):
        return refuse("roll_unknown")
    called = None if secret else crew.require_answer(call, question, subject.key)
    if not secret and (number := unfinished(call.tx, call.character, call.channel)):
        return refuse("roll_unfinished", number=shown_ids.shown(call.tx, number))
    project = None
    if "event" in options:
        if secret or question or spend or set(options) - {"event", "skill", "advantage", "disadvantage"}:
            return refuse("roll_unknown")
        project = downtime.prepare(call, options.pop("event"), subject)
        if isinstance(project, Outcome):
            return project
    procedure = None
    if "procedure" in options:
        if secret or question or spend or "weapon" in options:
            return refuse("roll_unknown")
        procedure = care.prepare(call, options.pop("procedure"), subject)
        if isinstance(procedure, Outcome):
            return procedure
    attack = None
    if "weapon" in options:
        if secret or question or spend:
            return refuse("roll_unknown")
        attack = attacks.prepare(call, subject, options)
        if isinstance(attack, Outcome):
            return attack
    specs = {item.key: item for item in check_options()}
    options = option_values(specs, options)
    if options is None:
        return refuse("roll_unknown")
    bonus, reason = options["bonus"], options["reason"]
    if bonus is not None or reason is not None:
        if (bonus is None or not specs["bonus"].accepts(bonus) or subject.kind == "panic"
                or not specs["reason"].accepts(reason) or not reason or not reason.strip()
                or not reason.isprintable() or len(reason) > 60):
            return refuse("roll_need_reason")
        reason = reason.strip()
        if any(not (ch.isalnum() or ch in " '-’") for ch in reason):
            return refuse("roll_plain_reason")
        options["reason"] = reason
    skill, muted, effects = None, False, None
    if selected := options.get("skill"):
        choice = sheet.roll_skill(call.tx, call.character, selected)
        if isinstance(choice, Outcome):
            return choice
        if subject.kind == "panic":
            return refuse("roll_skill")
        skill, muted, effects = choice
    if spend and (subject.kind != "panic" or spend is not True):
        return refuse("crew_spent")
    label = render("hit_label", name=escape_typed(attack["profile"]["name"])) if attack else subject.label
    test = call.journal.reserve(subject.key, label, visibility="concealed" if secret else "public")
    return throw(call, test, subject, options, skill, muted=muted, effects=effects, secret=secret, spend=spend,
                 attack=attack, procedure=procedure, project=project, called=called)


def consequence(row, roll):
    """Apply in resolution order. An earlier excess survives later relief."""
    pending = 0
    notes = []
    cap = content().rules["cap"]
    for item in roll["rows"]:
        if item.get("deferred"):
            continue
        if "condition" in item:
            code = "echo:" + str(item["face"]) if "echo" in item else item.get("code")
            notes.append((code, item["name"] + " · " + item["condition"]))
        if item.get("timed") or "duration" in item:
            note = item["name"] + " · " + item["manual"]
            if "duration" in item:
                note += " · " + duration_text(item)
            notes.append(("timer", note))
        if "minimum" in item:
            floor = row["minimum"] + item["minimum"]
            if floor > cap:
                item["manual_floor"] = floor
            else:
                row["minimum"] = floor
        if "wounds" in item:
            row["max_wounds"] -= item["wounds"]
            if row["max_wounds"] <= row["wounds"]:
                item["danger"] = True
        excess = rules.stress(row, item.get("stress", 0) - item.get("amount", 0))
        if excess:
            item["excess"] = excess
            pending += excess
    return pending, notes


def throw(call, test, subject, options, skill=None, *, muted=False, effects=None, secret=False,
          spend=False, attack=None, procedure=None, project=None, called=None):
    row = sheet.sheet(call.tx, call.character)
    panic = subject.kind == "panic"
    plus, minus = options.get("advantage", False), options.get("disadvantage", False)
    bonus = options.get("bonus") or 0
    applied, manual = [], []
    if attack:
        plus, minus = attacks.difficulty(attack, plus, minus, applied)
    if spend:
        crew.spend(call, row)
        plus = True
        applied.append(render("crew_used"))
    reverse = []
    if effects is None:
        effects = list(sheet.active(call.tx, call.character))
    if any(code == "mute" for code, _ in effects):
        manual.append(render("sheet_bind"))
    for code, note in effects:
        name = note.partition(" · ")[0]
        if code == subject.kind + "_minus":
            applied.append(render("effect_minus", name=name))
            minus = True
        elif code == "reverse" and not panic:
            reverse.append(name)
        elif muted and code == "mute:" + skill["code"]:
            applied.append(render("effect_mute", name=name))
        elif code in (None, "timer"):
            manual.append(escape_typed(note))
        elif code.startswith("echo:"):
            applied.append(render("crew_echo", note=escape_typed(note)))
    if subject.kind == "rest":
        from moshbot import fittings
        plus = fittings.rest(call, applied, manual) or plus
    if called and called.get("distress_minus"):
        minus = True
        applied.append(render("eco_minus"))
    edge = int(plus) - int(minus)
    target = subject.value + bonus + (skill["bonus"] if skill and not muted else 0)
    faces = call.dice(1 + abs(edge), len(content().panic) if panic else 100)
    if panic:
        roll = rules.panic(faces, target, edge)
    else:
        faces = [face % 100 for face in faces]
        roll = rules.check(faces, target, edge, subject.kind == "rest", bool(reverse))
        if reverse and any(f % 11 == 0 and rules.check([f], target, 0)["passed"] for f in faces):
            applied.extend(render("effect_reverse", name=name) for name in reverse)
        roll["fixed"] = roll["kept"] == 0 or roll["kept"] >= content().rules["failure"]
    roll.update(kind=subject.kind, label=subject.label, name=row["name"], base=subject.value, target=target,
                faces=faces, edge=edge, skill=skill, save=subject.parts.get("save"), muted=muted,
                bonus=bonus, reason=options.get("reason"), cancelled=plus and minus,
                applied=list(dict.fromkeys(applied)),
                manual=list(dict.fromkeys(manual)), automatic=call.rules.values["automatic_stress"],
                responses=crew.response(row, subject, not roll["passed"], roll["critical"],
                                   sheet.learned(call.tx, call.character).values(),
                                   accounts.account(call.tx, call.character)["response"]))
    if attack:
        attacks.fire(call, attack, roll["passed"], sheet.scores(call.tx, call.character))
        roll["attack"] = attack
        cards.mark_targets(call, roll)
    if secret:
        roll.update(overflow=0, changes=[], automatic=False)
        call.journal.reading(test, roll, (), (), source="thrown")
        call.journal.event("secret_test", call.character)
        return Outcome("done")
    if subject.kind == "save" and (call.campaign or "crew_stress" in content().classes.get(row["career"], {})):
        roll["code"] = subject.key
    if subject.kind == "rest":
        recovery = content().rules["recovery"]
        roll["recovery"] = render("rest_health", hours=recovery["hours"], save=content().saves[recovery["save"]])
        roll["recovery"] += " " + care.aid()
    if panic and roll["kept"] is None:
        roll["choices"] = [content().panic[n - 1] for n in faces]
    offer = care.begin(call, procedure, test, roll) if procedure else None
    result = apply_roll(call, test, row, roll, project)
    return replace(result, notify=offer.notify) if offer else result


def apply_roll(call, test, row, roll, project=None):
    before = row.copy()
    if project:
        stage, facts = downtime.resolve(call, row, roll, project)
        roll["downtime"] = [line.new for line in facts if line.key == "dock"]
        roll["activity"] = project["name"]
    panic = roll["kind"] in ("panic", "row", "relief", "draw")
    conditions = []
    overflow = 0
    if panic and not roll["passed"] and not roll.get("choices"):
        if "rows" not in roll:
            chain = roll.get("chain") or [content().panic[roll["kept"] - 1]]
            roll["rows"], roll["pending"] = rules.panic_rows(chain)
            if len(chain) > 1 or roll["pending"]:
                roll["chain"] = chain
        if roll["pending"] and 0 < len(roll.get("chain", ())) < 5:
            roll["drawing"] = roll.pop("rows")
        elif any(rules.needs_relief(item) for item in roll["rows"]):
            roll["waiting"] = roll.pop("rows")
        else:
            for item in roll["rows"]:
                if (d := item.get("duration")) and not item.get("deferred"):
                    item["time"] = call.dice(d["dice"], d["sides"])
            overflow, conditions = consequence(row, roll)
    elif not panic:
        amount = -roll["relief"] if roll["passed"] else content().rules["stress_gain"] if roll["automatic"] else 0
        overflow = rules.stress(row, amount)
    if roll.get("killed") and overflow:
        project["loss"] = overflow
        facts[0] = downtime.note(downtime.instruction("dead", project))
        roll["downtime"] = [facts[0].new]
    roll["overflow"] = overflow
    lines = [Line(k, before[k], row[k]) for k in ("minimum", "stress", "max_wounds") if before[k] != row[k]]
    roll["changes"] = [[v.key, v.old, v.new] for v in lines]
    for code, note in conditions:
        n = changes.add_condition(call.tx, call.character, note, code)
        lines.append(Line("condition", None, note, row=n))
    if lines or overflow or project:
        changes.save(call.tx, call.character, row, {})
    crew.offer(call, test, row, roll)
    if not call.journal.throws:
        version = call.journal.adjust(test, roll, (), ())
    else:
        version = call.journal.reading(test, roll, (), (), source="thrown")
    # A cause locks all offers. These consequences read the test and keep its follow-ups open.
    cause = (Version("test", test, version),)
    if project:
        downtime.record(call, test, version, project, stage, facts)
    if overflow:
        lines.append(Line("overflow", 0, overflow))
    if lines:
        if panic:
            call.journal.event("panic", call.character, lines=tuple(lines), reads=cause)
        elif roll["passed"]:
            call.journal.event("rest", call.character, lines=tuple(lines), reads=cause)
        else:
            call.journal.event("stress", call.character, lines=tuple(lines), reads=cause)
    return Outcome("done")


def read_result(tx, record, now, sides):
    if record.rules_version != VERSION:
        raise results.UnknownVersion(record)
    first = record.history[0].record
    if record.visibility == "sealed":
        return Result(record.id, record.version, "waiting", render("death_title"), False, (), None)
    if first["kind"] == "contractor" and contractors.ruled(tx, record):
        first = dict(first, passed=False, critical=False)
    passed = first["passed"]
    return Result(record.id, record.version, passed, rules.verdict(first), not passed, (), first)


def report_reading(tx, test, result, viewer):
    if test.visibility == "sealed":
        if not results.reveal_address(tx, test.id):
            return None
        face, effect = death.released_reading(test)
        if type(face) is int and 0 <= face <= 9:
            return ReportReading((Throw(10, (face,)),), effect)
        return None
    # The full card shows these faces, even when it withholds the target.
    # Follow-up throws and damage have their own display rules.
    first = result.detail
    if first.get("automatic_hit") or first["kind"] not in ("stat", "save", "rest", "panic", "ship", "contractor", "horror"):
        return None
    faces = tuple(first["faces"])
    if not all(type(n) is int for n in faces):
        return None
    sides = test.history[0].throws[0].sides
    return ReportReading((Throw(sides, faces),), result.passed)


def required(test):
    if test.visibility != "public":
        return False, 0, (), ()
    first = test.history[0].record
    if first.get("killed"):
        return False, 0, (), ()
    panic = first["critical"] and not first["passed"] and not first.get("bankruptcy")
    last = test.history[-1].record
    return (panic and not any(v.record["kind"] == "panic" for v in test.history),
            last.get("overflow", 0), last.get("choices", ()), last.get("waiting") or last.get("drawing", ()))


def obligations(test):
    panic, loss, choices, waiting = required(test)
    if loss:
        yield "overflow", f"overflow ({loss})", render("roll_choose", n=loss)
    if panic:
        yield "panic", "Panic", render("roll_required")
    if choices:
        yield "choice", "Panic choice", " or ".join(f'{c["face"]} · {c["name"]}' for c in choices)
    if waiting:
        if test.history[-1].record.get("drawing"):
            yield "draw", "Panic draw", render("panic_draw")
        else:
            yield "relief", "relief", render("relief_ordinary")


def retired(tx, test):
    # The host ends every outstanding part of this reading together.
    kind = next(obligations(test), None)
    return kind and recovery.abandoned(tx, test.character, kind[0], test.id)


def retirement_reason(tx, event):
    row = tx.execute("SELECT kind FROM events WHERE event_id=?", event).fetchone()
    return "roll_retired" if row[0] == "sheet.retired" else "roll_abandoned"


def outstanding(tx, test):
    return any(required(test)) and not retired(tx, test)


def reversible(tx, test):
    """Only undo the latest sheet event, never a consequence a later roll has used."""
    first = test.history[0].record
    if first.get("downtime") or first["passed"] or any(v.record["kind"] == "panic" for v in test.history):
        return None
    items = standing.undoable(tx, test.id, character=test.character, kinds=("stress", "overflow"))
    return items if items and items[-1].kind == "stress" else None


def loss_key(code):
    # Offer addresses allow twenty characters. Subjects also bind the full code.
    return "loss_" + code if len(code) <= 15 else "long_" + hashlib.sha256(code.encode()).hexdigest()[:15]


RELIEF = {"ordinary": 0, "better": 1, "worse": -1}
DRAWS = {"draw": 0, "draw_plus": 1, "draw_minus": -1}

def offers_for(tx, position, viewer, place, now):
    test = position.test
    if not test or test.visibility != "public" or test.history[0].record["kind"] in ("horror", "contractor", "ship", "enemy") or not test.character or not tx.execute(
            "SELECT 1 FROM characters WHERE character_id=?", (test.character,)).fetchone():
        return ()
    if retired(tx, test):
        return ()
    panic, loss, choices, waiting = required(test)
    offers = []

    def button(key, label, **options):
        offers.append(Offer((), None, position.reads, key, label, **options))

    if panic:
        button("panic", render("roll_required"), style="danger", unavailable="unavailable" if loss else None,
               show_unavailable=True)
        for key, mark in (("plus", "[+]"), ("minus", "[−]")):
            button(key, render("roll_panic") + " " + mark, unavailable="unavailable" if loss else None,
                   show_unavailable=True)
        if test.campaign and content().classes.get(sheet.sheet(tx, test.character)["career"], {}).get("session_edge"):
            ready = not loss and crew.can_spend(tx, test.campaign, test.channel, test.character, test.roller)
            for key in ("class", "class_minus"):
                button(key, render("crew_" + key), unavailable=None if ready else "unavailable", show_unavailable=True)
    if loss:
        keys = tuple(map(loss_key, content().scores))
        button("overflow", render("roll_choose", n=loss), style="danger", opens=Menu(keys))
        for key, (code, name) in zip(keys, content().scores.items()):
            button(key, f"{name} −{loss}", subjects=(code,))
    for item in choices:
        button("row" + str(item["face"]), f'{item["face"]} · {item["name"]}', style="danger")
    if test.history[-1].record.get("drawing"):
        for key in DRAWS:
            button(key, render("panic_" + key))
    elif waiting:
        for key in RELIEF:
            button(key, render("relief_" + key))
    if reversible(tx, test):
        button("undo", render("roll_undo"))
    return tuple(offers)


def answer(call, about, key, typed):
    test = results.position(call.tx, about, call.now).test
    if not test or call.character != test.character or not call.character or call.actor != test.roller:
        return Outcome("refused", "not_yours")
    if event := retired(call.tx, test):
        return refuse(retirement_reason(call.tx, event))
    panic, loss, choices, waiting = required(test)
    row, numbers = sheet.sheet(call.tx, call.character), sheet.scores(call.tx, call.character)
    if (note := sheet.repair(row, numbers)) and key != "undo":
        return refuse("roll_missing", note=note)
    if panic and not loss and key in ("panic", "plus", "minus", "class", "class_minus"):
        subject = resolve_subject(call, "panic", call.character, None, "check")
        if isinstance(subject, Outcome):
            return subject
        return throw(call, test.id, subject, dict(advantage=key == "plus", disadvantage=key in ("minus", "class_minus")),
                     spend=key in ("class", "class_minus"))
    last = test.history[-1].record
    if last.get("drawing"):
        if key not in DRAWS:
            return refuse("out_of_date")
        edge = DRAWS[key]
        table = content().panic
        faces = call.dice(1 + abs(edge), len(table))
        roll = dict(kind="draw", passed=False, edge=edge, faces=faces, chain=last["chain"])
        if len(set(faces)) > 1:
            roll["choices"] = [table[n - 1] for n in faces]
        else:
            roll["chain"] = [*last["chain"], table[faces[0] - 1]]
        return apply_roll(call, test.id, row, roll)
    if waiting and key in RELIEF:
        rows = [item.copy() for item in waiting]
        rules.relief(rows, call.dice, RELIEF[key])
        roll = dict(kind="relief", passed=False, rows=rows, pending=test.history[-1].record["pending"])
        return apply_roll(call, test.id, row, roll)
    for item in choices:
        if key == "row" + str(item["face"]):
            roll = dict(kind="row", kept=item["face"], passed=False, chain=[*last.get("chain", ()), item])
            return apply_roll(call, test.id, row, roll)
    cause = (Version("test", test.id, test.version),)
    if key == "undo" and (undo := reversible(call.tx, test)):
        restored = []

        def restore(previous):
            lines = []
            for item in previous.lines:
                k = item["key"]
                if k == "stress":
                    row[k] = max(row["minimum"], item["old"])
                    restored.append([render("field_stress"), item["new"], row[k]])
                elif k.startswith("score:"):
                    numbers[k[6:]] = item["old"]
                    restored.append([content().scores[k[6:]], item["new"], item["old"]])
                if k != "overflow" or item["new"]:
                    lines.append(Line(k, item["new"], item["old"]))
            return tuple(lines)

        standing.take_back(call.journal, call.character, undo, "undo_stress", reads=cause, lines=restore)
        changes.save(call.tx, call.character, row, numbers)
        undo_record = dict(kind="undo", restored=restored)
        if "left" in test.history[0].record.get("attack", {}):
            undo_record["spent"] = True
        call.journal.adjust(test.id, undo_record, (), ())
        return Outcome("done")
    code = next((k for k in content().scores if loss_key(k) == key), None)
    if loss and code:
        old = numbers[code]
        if old - loss < -sheet.SCORE_LIMIT:
            return refuse("roll_limit")
        numbers[code] -= loss
        changes.save(call.tx, call.character, row, numbers)
        call.journal.event("overflow", call.character, reads=cause,
                           lines=(Line("score:" + code, old, numbers[code]), Line("overflow", loss, 0)))
        call.journal.adjust(test.id, dict(kind="loss", label=content().scores[code], before=old,
                                          after=numbers[code]), (), ())
        return Outcome("done")
    return Outcome("refused", "out_of_date")


def show_result(tx, position, viewer, place, size):
    test = position.test
    if not test or not position.reads:
        return Display(render("jr_unknown"), 0, (), (), "")
    if test.visibility == "sealed":
        return death.display(tx, test, size)
    first = test.history[0].record
    if first["kind"] in ("ship", "enemy"):
        from moshbot import ship_checks
        return ship_checks.display(tx, test, position.result, size, viewer, place)
    if first["kind"] == "contractor":
        return contractors.display(tx, test, position.result, size)
    if first["kind"] == "horror":
        return horrors.display(tx, test, viewer, place, size, rules.verdict(first))
    if size == "line":
        prefix = escape_typed(first["name"]) + " · " if test.campaign else ""
        lines = [f'{prefix}{test.label} · {rules.verdict(first)}']
    else:
        lines, notes = [], {}
        for v in test.history:
            lines.extend(describe(care.reading(tx, test.id, v.record), test.campaign))
            notes.update(dict.fromkeys(render("roll_manual", note=n) for n in v.record.get("manual", ())))
            notes.update(dict.fromkeys(v.record.get("responses", ())))
        if (place == "private" and viewer.user == test.roller and not first["passed"]
                and first["kind"] != "panic" and not first.get("downtime") and test.visibility == "public"
                and (first.get("overflow") or first["changes"]) and not reversible(tx, test)
                and not any(v.record["kind"] == "undo" for v in test.history)):
            lines.append(render("roll_undo_closed"))
        if warning := oxygen.reminder(tx, test.campaign):
            lines.append(warning)
        lines.extend(cards.targets(tx, test))
        lines.extend(chain_lines(test.history))
        lines.extend(notes)
        if test.visibility == "concealed":
            lines.append(render("secret_final"))
        lines.extend(crew.offer_lines(tx, test, viewer if place == "private" else None))
    panic, loss, choices, waiting = required(test)
    if event := retired(tx, test):
        lines.append(render(retirement_reason(tx, event)))
        panic, loss, choices = False, 0, ()
    elif test.history[-1].record.get("drawing"):
        lines.append(render("draw_required", n=test.history[-1].record["pending"]))
    elif waiting:
        relief = [x for x in waiting if "relief" in x and not x.get("deferred")]
        index, item = next((i, x) for i, x in enumerate(relief, 1) if rules.needs_relief(x))
        lines.append(render("relief_required", name=item["name"], face=item["face"], sides=item["relief"],
                            index=index, total=len(relief)))
    if choices:
        lines.append(render("roll_best" if test.history[-1].record["edge"] > 0 else "roll_worst"))
    if loss:
        lines.append(render("roll_due", n=loss))
    if panic:
        lines.append(render("roll_panic_due"))
    fields = ()
    if first.get("floors") and size != "line":
        fields = ((render("field_minimum"), render("dock_floors" if care.disputed(first) else "dock_same_floor",
                                                   **first["floors"])),)
    if first.get("downtime") and size != "line":
        fields = ((first["activity"], "\n".join(first["downtime"])),)
    if size != "line":
        lines.append(f"<@{test.roller}>")
    return Display(escape_typed(first["name"]) + " · " + rules.verdict(first),
                   0x287A59 if first["passed"] else 0xB54841, tuple(lines), fields,
                   Footer(number=test.shown))
