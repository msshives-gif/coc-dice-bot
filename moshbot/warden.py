"""Signed receipts, confirmed adjustments and accepted crew effects."""
import json

from dataclasses import replace

from engine.table import pings
from engine.table import shown_ids
from engine.storage import questions
from engine.table import audience, contracts, results
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome, Version
from engine.text.i18n import render
from engine.text.post_text import escape_typed

from moshbot import accounts, campaigns, care, combat, crew, downtime, oxygen, rules, sheet
from moshbot.content import content


def field_key(text):
    for key in sheet.COUNTERS:
        if text.casefold() in (key, render("field_" + key).casefold()):
            return key
    for code, name in content().scores.items():
        if text.casefold() in (code, name.casefold(), "score:" + code):
            return "score:" + code


def adjustment(row, numbers, field, amount, loss):
    key = field_key(field)
    if not key or type(amount) is not int:
        return refuse("warden_field")
    before = row.copy()
    if key.startswith("score:"):
        code = key[6:]
        if code not in numbers:
            return refuse("sheet_invalid")
        if not amount:
            return refuse("warden_score_same", field=content().scores[code], value=numbers[code])
        loss, amount = key, -amount
    else:
        if not amount:
            return refuse("warden_field")
        if key == "stress":
            amount = rules.stress(row, amount)
        else:
            row[key] += amount
            amount = 0
        if key == "minimum":
            row["stress"] = max(row["minimum"], row["stress"])
        if not 0 <= row["minimum"] <= row["stress"] <= content().rules["cap"]:
            return refuse("sheet_floor", cap=content().rules["cap"])
        if (not 0 <= row["health"] <= row["max_health"] or row["max_health"] < 1 or row["wounds"] < 0
                or key == "max_wounds" and row[key] < 0 or row[key] > sheet.SCORE_LIMIT):
            return refuse("sheet_bounds")
    lines = [Line(k, before[k], row[k]) for k in sheet.COUNTERS if before[k] != row[k]]
    if amount:
        target = "score:" + loss if loss in content().scores else field_key(loss or "")
        if not target or not target.startswith("score:") or target[6:] not in numbers:
            return refuse("warden_loss", n=amount)
        old = numbers[target[6:]]
        if abs(old - amount) > sheet.SCORE_LIMIT:
            return refuse("warden_score_limit", field=content().scores[target[6:]], old=old, new=old - amount,
                          low=-sheet.SCORE_LIMIT, high=sheet.SCORE_LIMIT)
        numbers[target[6:]] -= amount
        lines.append(Line(target, old, old - amount))
    return lines or refuse("warden_same")


def summary(lines):
    body = []
    for line in lines:
        if line.key == "dock":
            body.append(line.new)
        elif line.key == "skill":
            body.append(render("dock_added", skills=content().skills[line.new]["name"]))
        elif line.key == "credits":
            body.append(accounts.credit_text(line))
        elif line.key == "condition":
            body.append(render("warden_remove" if line.old else "warden_add", note=escape_typed(line.old or line.new)))
        elif line.key in ("call", "session", "crew", "combat", "impact", "care"):
            body.append(line.new)
        else:
            label = sheet.name_of(None, "value", line.key, None, None, None)
            body.append(render("roll_change", field=label, old=line.old, new=line.new))
    return "\n".join(body)


def change(call, change):
    if change.kind == "crew" and change.data.get("everyone"):
        data = change.data
        ready, excess = crew.group_targets(call.tx, call.campaign, call.channel, data["test"], data["slot"])
        if not ready:
            if excess:
                return refuse("ship_choices", button=crew.take_button(call.tx, data["test"], data["slot"]))
            return refuse("crew_closed")
        owners = []
        for target in ready:
            result = individual(call, change, target, excess if target == ready[-1] else ())
            if result.status != "done":
                return result
            owners.extend(result.notify)
        # Each individual already excluded self changes and kept new required rolls for other owners.
        return Outcome("done", notify=pings.RollCall(owners))
    return individual(call, change, call.character)


def remaining(tx, test, slot, owners):
    owed = ", ".join(f"<@{owner}> #{n}" for n, owner in owners)
    return render("ship_remaining", sheets=owed, button=crew.take_button(tx, test, slot))


def individual(call, change, n, pending=()):
    data, tx, cid = change.data, call.tx, call.campaign
    op = data["operation"]
    if op in ("pay", "debt", "score"):
        return accounts.change(call, data)
    if op in ("close", "ruling", "graduate"):
        writer = {"close": downtime.close, "ruling": downtime.choose_basis, "graduate": downtime.complete}[op]
        result = writer(call, data)
        if result.status == "done":
            return replace(result, notify=pings.recipients(call.actor, tx=tx, changed=(n,)))
        return result
    if op == "oxygen":
        return oxygen.change(call, data)
    if op == "care" or "care_event" in data:
        return care.settle(call, change)
    if op == "fight":
        return combat.change(call, change)
    if op == "session":
        old, _ = crew.session(tx, cid)
        body = render("warden_start", campaign=cid, number=old+1)
        if not call.confirmed:
            return Outcome("needs", need=Need(("session",), body, {"number": old+1}))
        body = render("warden_started", campaign=cid, number=old+1)
        if closed := accounts.closing_claims(tx, cid):
            body += "\n" + closed
        event = call.journal.event("session", None, lines=(Line("session", None, body),))
        accounts.session_offer(call, event)
        return Outcome("done")

    row, numbers = sheet.sheet(tx, n), sheet.scores(tx, n)
    save = None
    lines = []
    if op == "crew":
        test, slot = data["test"], data["slot"]
        effect = crew.lookup(tx, cid, call.channel, test, slot)
        if not effect or n not in crew.open_for(tx, test, effect):
            return refuse("crew_closed")
        aboard = effect["scope"] == "aboard"
        text = render("crew_from", number=shown_ids.shown(tx, test), effect=crew.description(effect))
        lines.append(Line("crew", None, text, asked=test, row=slot))
        if pending:
            owners = [(k, campaigns.player(tx, cid, k)) for k in pending]
            lines.append(Line("crew", None, remaining(tx, test, slot, owners)))
        save = effect["save"]
        if save and save not in content().saves:
            return refuse("crew_closed")
        if not save and effect["amount"]:
            excess = max(0, row["stress"] + effect["amount"] - content().rules["cap"])
            if excess != data["excess"]:
                return refuse("crew_recheck")
            result = adjustment(row, numbers, "stress", effect["amount"], data.get("loss"))
            if isinstance(result, Outcome):
                return result
            lines.extend(result)
    elif op == "adjust":
        lines = adjustment(row, numbers, data["field"], data["amount"], data.get("loss"))
        if isinstance(lines, Outcome):
            return lines
    elif op == "condition":
        note, remove = data["note"], data["remove"]
        if bool(note) == bool(remove):
            return refuse("warden_condition")
        if remove:
            old = tx.execute("SELECT note FROM mosh_conditions WHERE condition_id=? AND character_id=? "
                             "AND code IS NOT 'private'", (remove, n)).fetchone()
            if not old:
                return refuse("warden_condition")
            lines.append(Line("condition", old[0], None, row=remove))
        elif not note.strip() or not note.isprintable() or len(note) > 140:
            return refuse("warden_condition")
        else:
            lines.append(Line("condition", None, note.strip()))
    elif op == "withdraw":
        pending = crew.outstanding(tx, cid, data["question"])
        if not pending or pending[0] != n:
            return refuse("crew_gone")
        key = "crew_withdraw" if call.confirmed else "crew_withdraw_prompt"
        lines.append(Line("call", None, render(key, key=data["question"], label=json.loads(pending[2])["label"],
                                               channel=pending[1])))
    elif op == "call":
        save = "panic"
        lines.append(Line("call", None, render("warden_due")))
    points = accounts.contribution(tx, n)
    if row["minimum"] < points:
        if op != "adjust" or not data.get("whole"):
            return accounts.floor_refusal(tx, n, row["minimum"])
        lines.append(Line("dock", None, render("dock_override", old=points, new=row["minimum"])))
        if call.confirmed:
            accounts.protect(tx, n, accounts.account(tx, n)["debtors"], row["minimum"])
    panic = op == "crew" and effect.get("panic")
    changed = op in ("adjust", "condition") or op == "crew" and not save and effect["amount"]
    if save or panic:
        prompt = "crew_due" if panic or save == "panic" else "crew_save_due"
        owner = campaigns.player(tx, cid, n)
        lines.append(Line("call", None, render(prompt, owner=owner)))
    if row["health"] == 0 or row["wounds"] >= row["max_wounds"]:
        lines.append(Line("call", None, render("sheet_danger")))
    if (call.authority in audience.gm_roles() and not call.confirmed
            and not (op == "crew" and (aboard or data.get("everyone")))):
        body = summary(lines)
        if op == "adjust" and any(line.key.startswith("score:") and sheet.needs_warden(line.new) for line in lines):
            body += "\n" + render("warden_score_check", low=sheet.SCORE_ENTRY.usual[0], high=sheet.SCORE_ENTRY.usual[1])
        preview = render("warden_preview", name=escape_typed(row["name"]), sheet=n, campaign=cid,
                         body=body, delivery=render("warden_public" if data["linked"] else "camp_change_unlinked"))
        seat = campaigns.Roster(tx).membership_revision(cid, campaigns.player(tx, cid, n))
        return Outcome("needs", need=Need(("cast",), preview, dict(revision=row["revision"], seat=seat)))
    if op == "withdraw":
        if not questions.finish(tx, data["question"], "withdrawn", call.actor, "withdraw"):
            return refuse("crew_gone")
        if not data["linked"]:
            lines.append(Line("call", None, render("crew_withdraw_unlinked")))
    elif op == "condition":
        if remove:
            tx.execute("DELETE FROM mosh_conditions WHERE character_id=? AND condition_id=?", (n, remove))
            care.target_cleared(tx, n, "warden", condition=remove)
        else:
            from moshbot import changes  # changes dispatches here
            key = changes.add_condition(tx, n, note.strip())
            lines[0] = Line("condition", None, note.strip(), row=key)
        contracts.revise(tx, n)
    elif op == "adjust" or op == "crew" and not save and effect["amount"]:
        from moshbot import changes  # changes dispatches here
        changes.save(tx, n, row, numbers)
        if op == "adjust":
            care.note_fill(tx, n, row, lines, "warden")
    if op == "crew":
        tx.execute("UPDATE mosh_offers SET status='taken' WHERE test_id=? AND slot=? AND character_id=?",
                   (test, slot, n))
    if op == "withdraw":
        source, = tx.execute("SELECT event_id FROM question_records WHERE question_id=?", (data["question"],)).fetchone()
    else:
        source = None
    reads = (Version("test", test, 1),) if op == "crew" and aboard else ()
    event = call.journal.event(op, n, lines=tuple(lines), follows=source, reads=reads)
    if save or panic:
        crew.ask(call, event, "panic" if panic else save, character=n)
        if str(owner) == str(call.actor):
            return Outcome("done", notify=pings.recipients(call.actor, tx=tx, invited=(n,)))
        return Outcome("done", notify=pings.RollCall([owner]))
    return Outcome("done", notify=pings.recipients(call.actor, tx=tx, changed=(n,) if changed else ()))


SIGNED = ("close", "ruling", "pay", "debt", "score", "graduate", "oxygen", "care", "fight", "adjust", "condition", "crew", "call", "withdraw", "secret_test", "session")


def notice(tx, event, revealed, settled=False, *, care_end=None):
    n, name, actor, when, cid, kind, raw, request, key = event
    if kind == "secret_test":
        text = render("secret_notice", name=escape_typed(name))
        if address := revealed.get(request):
            text += " " + render("secret_shared", number=address[0], channel=address[1])
    else:
        lines = [Line(**line) for line in json.loads(raw)]
        if care_end and kind == "care":
            # settle writes the next instruction last. Keep the benefit and the signed dice.
            lines[-1] = Line("care", None, care_end)
        if settled and kind == "crew":
            prefix = render("ship_remaining", sheets="\0", button="").split("\0")[0]
            offer = next((line for line in lines if line.key == "crew" and isinstance(line.asked, int)
                          and line.row is not None), None)
            for i, line in enumerate(lines):
                if line.key == "crew" and line.new.startswith(prefix):
                    owners = offer and crew.open_shares(tx, cid, offer.asked, offer.row)
                    if owners:
                        lines[i] = Line("crew", None, remaining(tx, offer.asked, offer.row, owners))
                    else:
                        lines.pop(i)
                    break
        call = settled and tx.execute("SELECT question_id,status,snapshot FROM question_records "
                                      "WHERE event_id=? AND kind='crew_check'", (key,)).fetchone()
        if call and (call[1] != "open" or not results.active(tx, cid)):
            # A required check that was answered or closed no longer reads as outstanding.
            lines = [line for line in lines if line.key != "call" or (
                line.new != render("warden_due") and "/campaign required" not in line.new)]
            state = "closed" if call[1] == "open" else call[1]
            lines.append(Line("call", None, crew.call_status(call[0], json.loads(call[2])["label"], state)))
        text = summary(lines)
    heading = render("warden_by", actor=actor, when=when, campaign=cid)
    if n:
        heading += f" · #{n} {escape_typed(name)}"
    return heading + "\n" + text


EVENTS = ("SELECT e.character_id,coalesce(c.name,'—'),e.actor,e.created_at,e.campaign_id,e.kind,e.lines,e.request,"
          "e.event_id "
          "FROM events e LEFT JOIN characters c USING(character_id) WHERE e.campaign_id IS NOT NULL ")


def receipts(tx, events, notify=()):
    rows = []
    for number in events:
        row = tx.execute(EVENTS + "AND e.event_id=?", (number,)).fetchone()
        if row and row[5] in SIGNED:
            rows.append(row)
    revealed = results.revealed_requests(tx, (row[7] for row in rows if row[5] == "secret_test"))
    for row in rows:
        text = notice(tx, row, revealed)
        yield combat.injury_post(text, notify) if row[5] == "fight" else text
    if warning := crew.call_overflow(notify):
        yield warning


def log(tx, n, owner):
    groups = {}
    events = tx.execute(EVENTS + "AND e.character_id=? ORDER BY e.event_id DESC", (n,)).fetchall()
    revealed = results.revealed_requests(tx, (row[7] for row in events if row[5] == "secret_test"))
    for event in events:
        if event[5] in SIGNED:
            key = "crew" if event[5] in ("crew", "care") and event[2] == owner else "warden"
            rows = groups.setdefault(key, [])
            text = notice(tx, event, revealed, settled=True)
            rows.append(contracts.Row(len(rows)+1, text.split("\n")[1][:75], text))
    for key, rows in groups.items():
        heading = render("crew_log" if key == "crew" else "warden_log")
        yield contracts.Section(key, heading, tuple(rows), heading=heading)
