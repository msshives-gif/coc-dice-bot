"""Explicit follow-ups. Every button rechecks its source inside the journal transaction."""
import json

from engine.storage.channel_links import linked_to_campaign
from engine.table import results
from engine.table.journal import Line, closed
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome, Version
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot import attack_records, cast, effects, sheet, wound_changes
from imbot.content import content
from imbot.payments import revise
from imbot.wounds import bonus


def status(tx, character):
    """Rest and aid have separate clocks. Only actual healing spends a use (p. 219)."""
    last = {}
    extra = 0
    for event, at, raw in tx.execute(
            "SELECT event_id,created_at,lines FROM events WHERE character_id=? AND "
            "kind IN ('heal','critical','damage','attack','attack_back','row_edit') ORDER BY event_id", (character,)):
        for line in json.loads(raw):
            if line["key"] == "critical" and line["new"] and line["old"] is None and "aid" in last:
                extra += 1
            if line["key"] == "recovery":
                last[line["new"]] = at
                if line["new"] == "aid" and extra:
                    extra -= 1
    return last, extra


def limit_text(tx, character):
    last, extra = status(tx, character)
    return [render("care_last", method=render("care_"+key), when=at) for key, at in last.items()] + (
        [render("care_extra", count=extra)] if "aid" in last else [])


def maximum(tx, character, event):
    rules = content().care
    if not rules or not event or attack_records.defeated(tx, character):
        return
    row = tx.execute("SELECT lines FROM events WHERE character_id=? AND event_id=? "
                     "AND kind IN ('damage','attack','attack_back','correct')", (character, event)).fetchone()
    if not row:
        return
    lines = json.loads(row[0])
    if not any(l["key"] == "maximum_check" for l in lines):
        return
    if tx.execute("SELECT 1 FROM events WHERE follows=? AND kind='condition'", (event,)).fetchone():
        return
    if tx.execute("SELECT 1 FROM events e, json_each(e.lines) l WHERE e.character_id=? AND e.event_id>? "
                  "AND e.kind IN ('heal','correct') AND json_extract(l.value,'$.key')='wounds' "
                  "AND json_extract(l.value,'$.old')>json_extract(l.value,'$.new')",
                  (character, event)).fetchone():
        return
    current, values, _, _ = sheet.wound_facts(tx, character)
    if values["maximum"] is not None and current >= values["maximum"]:
        return dict(test=rules["test"], failure=rules["fail"], event=event, label=render("care_max"))


def current(tx, character, ref):
    source, row, index = ref
    for kind, rid, label, _, rules in effects.sources(tx, character):
        if (kind, rid) == (source, row) and 0 <= index < len(rules):
            rule = rules[index]
            if rule.get("once") and marker(tx, character, "checked_"+source, row):
                return
            if rule.get("stop") and marker(tx, character, "stopped", row):
                return
            return dict(rule, ref=list(ref), label=label)


def marker(tx, character, key, row):
    return tx.execute("SELECT 1 FROM events e, json_each(e.lines) l WHERE e.character_id=? "
                      "AND e.kind IN ('damage','condition') AND json_extract(l.value,'$.key')=? "
                      "AND json_extract(l.value,'$.row')=? LIMIT 1", (character, key, row)).fetchone()


def prepare(call, subject, options):
    """Resolve the patient or the still-pending instruction before reserving a test."""
    tx, character = call.tx, call.character
    rules = content().care
    if "card_value" in options and subject.kind == "card":
        options = {"due": options["due"]}
    if not character or call.action.contest is not None or len(options) != 1:
        return refuse("state_changed")
    if "due" in options:
        data = options["due"]
        if "event" in data:
            task = maximum(tx, character, data["event"])
        else:
            task = current(tx, character, data["ref"])
        if not task or task != data or task.get("test") not in effects.match_keys(subject, None, None):
            return refuse("state_changed")
        return options, {"difficulty": task.get("difficulty", content().default)}
    data = options["care"]
    patient, wound = data["patient"], data["wound"]
    if not rules or patient == character or not (call.campaign and linked_to_campaign(tx, call.channel, call.campaign)
            and cast.eligible(tx, call.campaign, character) and cast.eligible(tx, call.campaign, patient)):
        return refuse("care_table")
    if subject.key != "skill:"+rules["skill"] and subject.parts.get("parent") != rules["skill"]:
        return refuse("care_training")
    name, = tx.execute("SELECT name FROM characters WHERE character_id=?", (patient,)).fetchone()
    info = dict(patient=patient, name=name, wound=wound)
    pair = rules["difficulty"]
    if wound:
        found = next((item for item in sheet.criticals(tx, patient) if item[0] == wound and not item[4]), None)
        if not found or "care" not in content().critical_wounds[found[3]]:
            return refuse("care_wound")
        info["entry"] = found[3]
        pair = content().critical_wounds[found[3]]["care"]
    else:
        value = bonus(sheet.scores(tx, character).get(rules["bonus"]))
        if subject.parts.get("advances", 0) < rules["advances"] or value is None:
            return refuse("care_training")
        info["bonus"] = value
    return {"care": info}, {"difficulty": pair[0 if data["combat"] else 1]}


def settle(call, test, task):
    """This test resolves a consequence now, so lock the result that changed the sheet."""
    from imbot.history import reconstruct  # history renders these follow-ups
    passed = reconstruct(results.recorded_test(call.tx, test)).reading().final.passed
    lines = []
    if task.get("once"):
        lines.append(Line("checked_"+task["ref"][0], None, 1, row=task["ref"][1]))
    names = [task.get("success")] if passed else [task.get("failure"), task.get("extra")]
    for i, name in enumerate(names):
        if name:
            lines += wound_changes._apply_condition(call.tx, call.character, name, None, task["label"],
                                                    "" if i else task.get("until", ""))[1]
    if passed and task.get("clear"):
        row = task["ref"][1]
        found = next((r for r in sheet.conditions(call.tx, call.character) if r[0] == row), None)
        if found and not found["load"]:
            call.tx.execute("DELETE FROM im_conditions WHERE character_id=? AND condition_id=?", (call.character, row))
            lines.append(Line("condition", found["grade"], None, found["name"], row))
    change = "clear" if any(l.new is None for l in lines) else "done" if any(l.key == "condition" for l in lines) else "same"
    lines.append(Line("resolution", None, change))
    call.journal.event("condition", call.character, lines=tuple(lines), follows=task.get("event"),
                       causes=(Version("test", test, 1),))
    revise(call.tx, call.character)
    return Outcome("done", notify=cast.changes(call))


def offer(info, result):
    if not result.passed:
        return render("care_missed", patient=escape_markdown(info["name"]))
    if info["wound"]:
        return render("care_treat", patient=escape_markdown(info["name"]), row=info["wound"])
    return render("care_offer", patient=escape_markdown(info["name"]), amount=result.detail.final.score+info["bonus"])


def recover(call, data):
    """A press never supplies a healing amount. Resolve the saved reading again (pp. 219, 356)."""
    tx, character, rules = call.tx, call.character, content().care
    if not rules:
        return refuse("state_changed")
    cause = ()
    if "test" in data:
        number = data["test"]
        test = results.recorded_test(tx, number)
        info = test.history[0].record.get("care")
        if (not info or info["patient"] != character or test.channel != call.channel or not test.campaign
                or not linked_to_campaign(tx, call.channel, test.campaign)
                or not cast.eligible(tx, test.campaign, character)
                or call.campaign not in (None, test.campaign) or test.version != data["version"]):
            return refuse("state_changed")
        if closed(tx, number):
            return refuse("state_already")
        result = results.position(tx, results.About("test", number), call.now).result
        if not result.passed:
            return refuse("state_changed")
        cause = (Version("test", number, test.version),)
        if info["wound"]:
            found = wound_changes._critical_row(call, {"row": info["wound"]})
            if not found or found["entry"] != info["entry"] or found["treated"]:
                return refuse("state_changed")
            if not call.confirmed:
                text = render("care_verify", treatment=escape_markdown(content().critical_wounds[info["entry"]]["treatment"]))
                return Outcome("needs", need=Need(("treatment",), text, {"row": info["wound"]}))
            return wound_changes.treat(call, {"row": info["wound"]}, True, causes=cause)
        amount = result.detail.final.score + info["bonus"]
        method = "aid"
    else:
        value = sheet.derived(tx, character)["toughness"]
        if value is None:
            return refuse("care_blank")
        amount = value * rules["rest"][int(data["full"])]
        method = "rest"
    if amount <= 0:
        return refuse("care_zero")
    last, extra = status(tx, character)
    warning = method in last and not (method == "aid" and extra)
    return wound_changes.healing(call, {"amount": amount}, causes=cause, method=method, warn=warning)


def ongoing(call, data):
    task = current(call.tx, call.character, data["ref"])
    if not task or task != data:
        return refuse("state_changed")
    if task["op"] == "gain":
        row, lines = wound_changes._apply_condition(call.tx, call.character, task["name"], None, task["label"], "")
        if task.get("once"):
            lines.append(Line("checked_"+task["ref"][0], None, 1, row=task["ref"][1]))
        wound_changes._record(call, "condition", (*lines, wound_changes._ending(call.tx, row),
                                                Line("resolution", None, "done")), facts=False)
        return Outcome("done", detail=Msg("state_given"))
    if task["op"] != "damage":
        return refuse("state_changed")
    if sheet.derived(call.tx, call.character)["maximum"] is None:
        return refuse("care_blank")
    amount = call.dice(1, task["sides"])[0] if "sides" in task else task["amount"]
    return wound_changes.damage(call, {"amount": amount}, task=task)
