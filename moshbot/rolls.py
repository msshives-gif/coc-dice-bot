"""One test per post. A required Panic throw adds a reading, leaving the original verdict intact."""
import hashlib
import json

from engine.table import audience, contracts as c, results
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Display, Footer, Menu, Offer, Option, Outcome, Result, Rules, Subject, Version, option_values
from engine.text.i18n import render
from engine.text.post_text import escape_markdown

from moshbot import accounts, attacks, cards, care, changes, contractors, crew, death, downtime, horrors, oxygen, rules, sheet
from moshbot.content import content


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

def start_test(call, subject, options, contest, replaces):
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
    if not secret:
        crew.require_answer(call, question, subject.key)
    # A follow-up belongs to its original channel. Do not strand a sheet if a room disappears.
    last = call.tx.execute("SELECT test_id FROM tests WHERE character_id=? AND channel=? AND visibility='public' "
                           "ORDER BY test_id DESC LIMIT 1", (call.character, call.channel)).fetchone()
    if not secret and last and any(required(results.recorded_test(call.tx, last[0]))):
        return refuse("roll_unfinished", number=last[0])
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
    skill = None
    if selected := options.get("skill"):
        effects = {k for k, _ in sheet.active(call.tx, call.character)}
        if "mute" in effects and not any(k and k.startswith("mute:") for k in effects):
            return refuse("sheet_bind")
        if not specs["skill"].accepts(selected):
            return refuse("roll_skill")
        known = set(sheet.learned(call.tx, call.character).values())
        skill = next((s for k, s in content().skills.items() if k in known
                      and selected.casefold() in (k, s["name"].casefold())), None)
        if not skill or subject.kind == "panic":
            return refuse("roll_skill")
    if spend and (subject.kind != "panic" or spend is not True):
        return refuse("crew_spent")
    label = render("hit_label", name=escape_markdown(attack["profile"]["name"])) if attack else subject.label
    test = call.journal.reserve(subject.key, label, visibility="concealed" if secret else "public")
    return throw(call, test, subject, options, skill, secret=secret, spend=spend,
                 attack=attack, procedure=procedure, project=project)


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


def throw(call, test, subject, options, skill=None, *, secret=False, spend=False, attack=None, procedure=None, project=None):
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
    reverse, muted = [], False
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
        elif skill and code == "mute:" + skill["code"]:
            muted = True
            applied.append(render("effect_mute", name=name))
        elif code in (None, "timer"):
            manual.append(escape_markdown(note))
        elif code.startswith("echo:"):
            applied.append(render("crew_echo", note=escape_markdown(note)))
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
    if subject.kind == "save" and (call.campaign or "crew_stress" in content().classes[row["career"]]):
        roll["code"] = subject.key
    if subject.kind == "rest":
        recovery = content().rules["recovery"]
        roll["recovery"] = render("rest_health", hours=recovery["hours"], save=content().saves[recovery["save"]])
        roll["recovery"] += " " + care.aid()
    if panic and roll["kept"] is None:
        roll["choices"] = [content().panic[n - 1] for n in faces]
    if procedure:
        care.begin(call, procedure, test, roll)
    return apply_roll(call, test, row, roll, project)


def duration_text(item):
    d = item["duration"]
    return render("duration", dice=", ".join(map(str, item["time"])), amount=sum(item["time"]), unit=d["unit"])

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


def required(test):
    if test.visibility != "public":
        return False, 0, (), ()
    first = test.history[0].record
    if first.get("killed"):
        return False, 0, (), ()
    panic = first["critical"] and not first["passed"]
    last = test.history[-1].record
    return (panic and not any(v.record["kind"] == "panic" for v in test.history),
            last.get("overflow", 0), last.get("choices", ()), last.get("waiting") or last.get("drawing", ()))


def reversible(tx, test):
    """Only undo the latest sheet event, never a consequence a later roll has used."""
    first = test.history[0].record
    if first.get("downtime") or first["passed"] or any(v.record["kind"] == "panic" for v in test.history):
        return None
    events = tx.execute("""
        SELECT e.event_id,e.lines,e.kind FROM events e JOIN test_versions c USING(request)
        WHERE c.test_id=? AND e.kind IN ('stress','overflow') AND e.character_id=?
          AND NOT EXISTS (SELECT 1 FROM tests t WHERE t.character_id=e.character_id AND t.test_id>?)
          AND NOT EXISTS (SELECT 1 FROM event_reversals r WHERE r.event_id=e.event_id)
        ORDER BY e.event_id DESC
    """, (test.id, test.character, test.id)).fetchall()
    if not events or events[-1]["kind"] != "stress":
        return None
    later = tx.execute("SELECT count(*) FROM events WHERE character_id=? AND event_id>=?",
                       (test.character, events[-1]["event_id"])).fetchone()[0]
    return events if later == len(events) else None


def loss_key(code):
    # Offer addresses allow twenty characters. Subjects also bind the full code.
    return "loss_" + code if len(code) <= 15 else "long_" + hashlib.sha256(code.encode()).hexdigest()[:15]


RELIEF = {"ordinary": 0, "better": 1, "worse": -1}
DRAWS = {"draw": 0, "draw_plus": 1, "draw_minus": -1}

def offers_for(tx, position, viewer, place, now):
    test = position.test
    if not test or test.visibility != "public" or test.history[0].record["kind"] in ("horror", "contractor") or not test.character or not tx.execute(
            "SELECT 1 FROM characters WHERE character_id=?", (test.character,)).fetchone():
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
        if test.campaign and content().classes[sheet.sheet(tx, test.character)["career"]].get("session_edge"):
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
        for previous, saved, _ in undo:
            lines = []
            for item in json.loads(saved):
                k = item["key"]
                if k == "stress":
                    row[k] = max(row["minimum"], item["old"])
                    restored.append([render("field_stress"), item["new"], row[k]])
                elif k.startswith("score:"):
                    numbers[k[6:]] = item["old"]
                    restored.append([content().scores[k[6:]], item["new"], item["old"]])
                if k != "overflow" or item["new"]:
                    lines.append(Line(k, item["new"], item["old"]))
            call.journal.event("undo_stress", call.character, reverts=previous, reads=cause, lines=tuple(lines))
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


def describe(roll, campaign=None):
    kind = roll["kind"]
    if kind == "undo":
        note = render("roll_undone" if campaign else "roll_undone_solo")
        if roll.get("spent"):
            note += " " + render("hit_spent")
        return [note] + [
            render("roll_change", field=k, old=a, new=b) for k, a, b in roll.get("restored", ())]
    if kind == "loss":
        return [render("roll_change", field=roll["label"], old=roll["before"], new=roll["after"])]
    if kind == "relief":
        lines = []
    elif kind == "draw":
        mark = {0: "", 1: " [+]", -1: " [−]"}[roll["edge"]]
        lines = [render("panic_faces", mark=mark, faces=", ".join(map(str, roll["faces"])))]
    elif kind == "row":
        lines = [render("roll_selected")]
    else:
        lines = dice_lines(roll)
    lines.extend(row_lines(roll.get("rows", ()), offered=bool(roll.get("crew"))))
    for k, old, new in roll["changes"]:
        lines.append(render("roll_change", field=render("field_" + k), old=old, new=new))
    return lines


def row_lines(rows, preview=False, offered=False):
    """Show only the current preview. Earlier versions would repeat each instruction."""
    lines = []
    for item in rows:
        if item.get("deferred"):
            continue
        lines.append(f'**{item["face"]} · {item["name"]}**')
        if preview:
            if "extra" in item:
                lines.append(render("roll_extra", count=item["extra"]))
            for key, sign in (("stress", "+"), ("minimum", "+"), ("wounds", "−")):
                if key in item:
                    field = "max_wounds" if key == "wounds" else key
                    lines.append(f'{render("field_" + field)} {sign}{item[key]}')
            if rules.needs_relief(item):
                lines.append(render("roll_relief_due", sides=item["relief"]))
            if duration := item.get("duration"):
                lines.append(render("roll_duration_due", count=duration["dice"], sides=duration["sides"],
                                    unit=duration["unit"]))
        if "amount" in item:
            mark = {0: "", 1: " [+]", -1: " [−]"}.get(item.get("edge", 0))
            dice = ", ".join(map(str, item.get("dice", [item["amount"]])))
            lines.append(render("roll_relief", sides=item["relief"], mark=mark, dice=dice, amount=item["amount"]))
        if "time" in item:
            lines.append(duration_text(item))
        if "excess" in item:
            lines.append(render("roll_excess", n=item["excess"]))
        if "condition" in item:
            key = "roll_condition" if item.get("code") else "roll_uncoded"
            if "echo" in item:
                key = "crew_echo"
            lines.append(item["condition"] if preview else render(key, note=item["condition"]))
            if item.get("code") == "mute":
                lines.append(render("sheet_bind"))
        if "all_stress" in item:
            lines.append(render("crew_order", n=item["all_stress"]))
        if "once" in item and not ((offered or preview) and ("all_stress" in item or "close_stress" in item)):
            lines.append(render("roll_once", note=item["once"]))
        if "manual" in item:
            lines.append(render("roll_manual", note=item["manual"]))
        if "manual_floor" in item:
            lines.append(render("roll_high", amount=item["manual_floor"]))
        if item.get("danger"):
            lines.append(render("sheet_danger"))
    return lines


def remaining(faces, rows):
    """The journal has draw order. Each missing child precedes its own parent's floor."""
    drawn = iter(faces)
    by_face = {item["face"]: item for item in rows}
    steps = []

    def visit():
        face = next(drawn, None)
        if face is None:
            steps.append(render("roll_draw"))
            return
        item = by_face[face]
        for _ in range(item.get("extra", 0)):
            visit()
        if steps:
            steps.append(render("roll_defer", name=item["name"], amount=item.get("minimum", 0)))

    visit()
    return " → ".join(steps)


def chain_lines(history):
    # The entry which drew the rows owns their dice. A later relief press owns the latest preview.
    def drawn(v):
        return v.record.get("drawing") or v.record.get("waiting") or v.record.get("rows")

    draw = next((v for v in history if drawn(v)), None)
    if not draw:
        return []
    current = next(v for v in reversed(history) if drawn(v))
    latest, rows = current.record, drawn(current)
    lines = []
    chain = next((v.record["chain"] for v in reversed(history) if v.record.get("chain")), ())
    if len(chain) > 1:
        faces = [item["face"] for item in chain]
        lines.append(render("roll_draws", faces=" → ".join(map(str, faces))))
    elif len(rows) > 1:
        # Earlier readings bundled extra throws with the initial Panic or row choice.
        start = 1 if draw.record["kind"] == "panic" else 0
        faces = [draw.record["kept"]] + [t.faces[0] for t in draw.throws[start:start + len(rows) - 1]]
        lines.append(render("roll_draws", faces=" → ".join(map(str, faces))))
    if latest.get("drawing"):
        if history[-1].record.get("choices"):
            lines.append(render("draw_select", n=latest["pending"]))
        for item in rows:
            if item.get("deferred"):
                lines.append(render("draw_parent", name=item["name"], count=item["extra"],
                                    floor=item.get("minimum", 0)))
    if latest.get("waiting") or latest.get("drawing") and any(not r.get("deferred") for r in rows):
        lines.append(render("roll_preview"))
        lines.extend(row_lines(rows, preview=True))
    if len(rows) > 1 and latest.get("pending") and not latest.get("drawing"):
        lines.append(render("roll_remaining", n=latest["pending"], steps=remaining(faces, rows)))
    if len(rows) > 1 and not chain:
        lines.append(render("roll_sign_scope"))
    elif any("time" in item for item in rows):
        lines.append(render("timer_sign"))
    return lines


def dice_lines(roll):
    kind = roll["kind"]
    panic = kind == "panic"
    label = roll["label"]
    edge = {0: "", 1: " [+]", -1: " [−]"}[roll["edge"]]
    if roll["skill"] or roll.get("bonus"):
        label += f' · {roll["base"]}'
    if skill := roll["skill"]:
        label += f' + {skill["name"]} {0 if roll.get("muted") else skill["bonus"]}'
    if roll.get("bonus"):
        label += f' + {roll["bonus"]} ({escape_markdown(roll["reason"])})'
    if roll["save"]:
        label += " · " + roll["save"]
    dice = [str(f) if panic else f"{f:02}" for f in roll["faces"]]
    if roll.get("choices"):
        lines = [render("roll_pair", label=label + edge, target=roll["target"], dice=", ".join(dice))]
    else:
        kept = str(roll["kept"]) if panic else f'{roll["kept"]:02}'
        lines = [render("roll_line", label=label + edge, op=">" if panic else "<", target=roll["target"],
                        dice=", ".join(dice), kept=kept, result=rules.verdict(roll))]
    if roll.get("cancelled"):
        lines.append(render("roll_cancelled"))
    lines.extend(roll.get("applied", ()))
    if roll.get("fixed"):
        lines.append(render("roll_fixed"))
    if roll["critical"] and "downtime" not in roll:
        lines.append(render("roll_critical_note"))
    if roll.get("attack"):
        lines.extend(attacks.lines(roll))
    if roll.get("care"):
        lines.append(roll["care"])
    if roll.get("recovery"):
        lines.append(roll["recovery"])
    if kind == "rest" and roll["passed"]:
        lines.append(render("roll_rest_note", amount=roll["relief"]))
    return lines


def show_result(tx, position, viewer, place, size):
    test = position.test
    if not test or not position.reads:
        return Display(render("jr_unknown"), 0, (), (), "")
    if test.visibility == "sealed":
        return death.display(tx, test, size)
    first = test.history[0].record
    if first["kind"] == "contractor":
        return contractors.display(tx, test, position.result, size)
    if first["kind"] == "horror":
        return horrors.display(tx, test, viewer, place, size, rules.verdict(first))
    if size == "line":
        prefix = escape_markdown(first["name"]) + " · " if test.campaign else ""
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
    if test.history[-1].record.get("drawing"):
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
    return Display(escape_markdown(first["name"]) + " · " + rules.verdict(first),
                   0x287A59 if first["passed"] else 0xB54841, tuple(lines), fields,
                   Footer(number=test.id))
