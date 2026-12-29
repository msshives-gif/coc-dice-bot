"""PSG 24–25, 38–39. A paid course or booking follows its sheet across restarts."""
import json

from engine.table import contracts, results
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Outcome, Version
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot import accounts, creation, rules, sheet
from moshbot.content import content


def project(tx, n, *, track=None, event=None):
    row = tx.execute("SELECT track,event_id,stage,terms,test_id FROM mosh_projects WHERE character_id=? "
                     "AND (track=? OR event_id=?)", (n, track, event)).fetchone()
    if row:
        return dict(track=row[0], event=row[1], stage=row[2], test=row[4], **json.loads(row[3]))


def save(tx, n, event, track, stage, terms):
    if not stage:
        tx.execute("DELETE FROM mosh_projects WHERE character_id=? AND track=?", (n, track))
        return
    values = {k: v for k, v in terms.items() if k not in ("track", "event", "test", "stage")}
    tx.execute("INSERT OR REPLACE INTO mosh_projects VALUES(?,?,?,?,?,?)",
               (n, track, event, terms.get("test"), stage, json.dumps(values)))


def skill_code(value):
    return next((k for k, s in content().skills.items()
                 if value.strip().casefold() in (k, s["name"].casefold())), None)


def names(codes):
    return ", ".join(content().skills[k]["name"] for k in codes)


def dice_text(throws, total):
    return render("dock_dice", dice=rules.dice_text(*throws, kept=total), total=total)


def instruction(stage, terms):
    if stage == "study":
        return render("dock_time", name=terms["name"], years=terms["years"])
    if stage == "quote":
        rate = terms["port"]["rate"]
        dice = dice_text(terms["throws"], terms["cost"] // rate)
        text = render("dock_quote", name=terms["name"], dice=dice, rate=rate, cost=terms["cost"])
        return text + (" " + render("dock_replaces") if terms.get("replaces") else "")
    if stage in ("check", "service"):
        return render("dock_check", name=terms["name"], label=content().scores[terms["subject"]])
    if stage == "pool":
        p = terms["port"]
        return render("dock_pool", n=terms.get("at_save", terms["available"]), dice=p["convert"], die=p["die"],
                      sign=" [+]" if p["plus"] else "")
    if stage == "basis":
        return render("dock_basis", above=terms["above"], current=terms["current"])
    if stage == "split":
        return render("dock_split", n=terms["left"], saves=", ".join(content().saves.values()))
    if stage == "choose":
        rule = terms["service"]
        tiers = content().creation["tiers"]
        text = render("dock_pick", n=rule["success" if terms["passed"] else "failure"], tier=tiers[0])
        if terms["critical"]:
            text += render("dock_alt", n=rule["expert"], tier=tiers[1])
        if terms["passed"]:
            text += render("dock_shift", stat=content().stats[rule["stat"]], n=rule["shift"])
        return text + " " + render("dock_missing_picks")
    if stage == "dead":
        loss = render("dock_fatal_loss", n=terms["loss"]) if terms.get("loss") else ""
        return render("dock_killed") + loss
    raise ValueError("Unknown downtime step")


def fields(tx, n):
    values = accounts.account(tx, n)
    text = render("dock_account", **values)
    if values["debtors"]:
        text += " " + render("dock_parties", n=values["debtors"], points=accounts.contribution(tx, n))
    yield render("dock_title"), text
    if values["response"]:
        yield render("dock_response"), content().classes[values["response"]]["response"]
    for stage, terms in projects(tx, n):
        text = instruction(stage, terms)
        # The field is already headed by the name its line starts with.
        yield terms["name"], text.removeprefix(terms["name"] + " · ")


def projects(tx, n):
    for stage, raw in tx.execute("SELECT stage,terms FROM mosh_projects WHERE character_id=? ORDER BY event_id", (n,)):
        yield stage, json.loads(raw)


def receipts(tx, events, place):
    from moshbot import warden
    for key in events:
        row = tx.execute("SELECT e.kind,e.character_id,c.name,e.lines,e.campaign_id FROM events e JOIN characters c USING(character_id) "
                         "WHERE e.event_id=?", (key,)).fetchone()
        if row and (row[0] in ("booking", "study", "course", "port", "conversion", "allocation", "grants", "basis")
                    or row[0] == "debtors" and (place == "private" or row[4])
                    or place == "private" and row[0] in ("funds", "survived")):
            if row[0] == "funds":
                yield render("sheet_saved")
            yield render("hit_receipt", sheet=row[1], name=escape(row[2]),
                         body=warden.summary([Line(**item) for item in json.loads(row[3])]))


def note(text):
    return Line("dock", None, text)


def change(call, data):
    n, tx, move = call.character, call.tx, data["move"]
    if not sheet.sheet(tx, n)["finished"]:
        return refuse("roll_draft")
    if move in ("funds", "debtors"):
        return accounts.change(call, data)
    if move == "survived":
        return accounts.claim(call, data["event"])
    if not content().downtime:
        return refuse("dock_missing")
    if move == "study":
        return study(call, data)
    if move == "complete":
        return complete(call, data)
    if move == "grants":
        return grants(call, data)
    if move == "allocate":
        return allocate(call, data)
    if move in ("above", "current"):
        return choose_basis(call, data)
    if move == "quote":
        return quote(call, data)
    item = project(tx, n, event=data.get("event"))
    if item and item["track"] == "leave:":
        if move in ("pay", "cancel") and item["stage"] == "quote":
            return booking(call, item, move)
        if move == "pool" and item["stage"] == "pool":
            return convert(call, item, data["edge"])
    return refuse(settled(tx, n, data.get("event")))


def settled(tx, n, event):
    row = tx.execute("SELECT kind,reason FROM events WHERE character_id=? AND follows=? "
                     "AND kind IN ('booking','downtime','close')", (n, event)).fetchone()
    if not row:
        return "dock_stale"
    if row[0] == "booking":
        return "dock_already_paid" if row[1] == "pay" else "dock_already_cancel"
    return "dock_already_closed" if row[0] == "close" else "dock_already_used"


def study(call, data):
    tx, n = call.tx, call.character
    code = skill_code(data["skill"])
    book = content()
    if not code:
        return refuse("dock_skill")
    known = set(sheet.learned(tx, n).values())
    if code in known or project(tx, n, track=code):
        return refuse("dock_known")
    if why := creation.prerequisite(code, known):
        return refuse("dock_needs", why=why)
    skill = book.skills[code]
    rule = book.downtime["service"]
    terms = dict(name=skill["name"], skill=code)
    if code == rule["fixed"][0]:
        if data["full_time"]:
            return refuse("dock_contract")
        terms.update(service=rule, subject=rule["stat"], years=rule["years"])
    else:
        rule = next(r for r in book.downtime["courses"] if r["tier"] == skill["tier"])
        terms.update(years=rule["years"] / 2 if data["full_time"] else rule["years"])
    terms["cost"] = rule["cost"]
    values = accounts.account(tx, n)
    line = accounts.cash(values, -terms["cost"], terms["name"])
    if isinstance(line, Outcome):
        return line
    lines = ([line] if terms["cost"] else []) + [note(instruction("study", terms))]
    if "service" in terms:
        lines.append(note(render("dock_service", label=book.stats[rule["stat"]])))
    if not call.confirmed:
        return accounts.preview(call, data, [(sheet.sheet(tx, n), lines)])
    accounts.store(tx, n, values)
    event = call.journal.event("study", n, lines=tuple(lines))
    save(tx, n, event, code, "study", terms)
    contracts.revise(tx, n)
    return Outcome("done")


def learn(tx, n, codes):
    rows = []
    for code in codes:
        if code not in sheet.learned(tx, n).values():
            key = tx.execute("INSERT INTO mosh_skills(character_id,code) VALUES(?,?)", (n, code)).lastrowid
            rows.append(Line("skill", None, code, row=key))
    return rows


def close(call, data):
    tx, n = call.tx, call.character
    track = skill_code(data["skill"]) if data.get("skill") is not None else "leave:"
    item = project(tx, n, track=track)
    if not item or item["stage"] not in ("study", "check") or "service" in item:
        return refuse("dock_close_only")
    lines = [note(render("dock_close", name=item["name"], cost=item["cost"]))]
    if not call.confirmed:
        return accounts.preview(call, data, [(sheet.sheet(tx, n), lines)])
    call.journal.event("close", n, lines=tuple(lines), follows=item["event"])
    save(tx, n, None, track, None, item)
    contracts.revise(tx, n)
    return Outcome("done")


def complete(call, data):
    tx, n = call.tx, call.character
    code = skill_code(data["skill"])
    item = project(tx, n, track=code)
    if not item or item["stage"] != "study":
        if code and tx.execute("SELECT 1 FROM events WHERE character_id=? AND kind IN ('course','graduate') "
                               "AND reason=?", (n, code)).fetchone():
            return refuse("dock_already_finished")
        return refuse("dock_stale")
    service = item.get("service")
    lines = [note(render("dock_finish", name=item["name"], years=item["years"]))]
    if service:
        lines.append(note(instruction("service", item)))
    elif code in sheet.learned(tx, n).values():
        lines.append(note(render("dock_held")))
    if not call.confirmed:
        return accounts.preview(call, data, [(sheet.sheet(tx, n), lines)])
    if not service:
        lines.extend(learn(tx, n, [code]))
    event = call.journal.event(data.get("operation", "course"), n, lines=tuple(lines), reason=code, follows=item["event"])
    save(tx, n, event, code, "service" if service else None, item)
    contracts.revise(tx, n)
    return Outcome("done")


def grants(call, data):
    from moshbot import changes
    tx, n = call.tx, call.character
    item = project(tx, n, event=data.get("event"))
    if not item or item["stage"] != "choose":
        return refuse("dock_stale")
    rule = item["service"]
    first, second = content().creation["tiers"][:2]
    choices = [skill_code(s) for s in (data["skill"], data.get("extra")) if s]
    known = set(sheet.learned(tx, n).values())

    def valid(tier, amount):
        return len(choices) == amount and all(content().skills[k]["tier"] == tier for k in choices)
    routes = [(first, rule["success" if item["passed"] else "failure"])]
    if item["critical"]:
        routes.append((second, rule["expert"]))
    if choices:
        if (None in choices or len(set(choices)) != len(choices) or not known.isdisjoint(choices)
                or not any(valid(*route) for route in routes)):
            return refuse("dock_choices", terms=instruction("choose", item))
        for code in choices:
            if why := creation.prerequisite(code, known):
                return refuse("dock_link", why=why)
        lines = [note(render("dock_added", skills=names(choices)))]
    else:
        available = [s["tier"] for k, s in content().skills.items()
                     if k not in known and not creation.prerequisite(k, known)]
        if any(available.count(tier) >= count for tier, count in routes):
            return refuse("dock_choices", terms=instruction("choose", item))
        lines = [note(render("dock_manual"))]
    row, scores = sheet.sheet(tx, n), sheet.scores(tx, n)
    if item["passed"]:
        lower = next((k for k, label in content().stats.items()
                      if (data.get("lower") or "").casefold() in (k, label.casefold())), None)
        if lower == rule["stat"] or not lower:
            return refuse("dock_choices", terms=instruction("choose", item))
        if lower in scores and scores[lower] < rule["shift"]:
            return refuse("dock_low", name=content().stats[lower], n=rule["shift"])
        for k, delta in ((rule["stat"], rule["shift"]), (lower, -rule["shift"])):
            if k not in scores or abs(scores[k]+delta) > sheet.SCORE_LIMIT:
                return refuse("roll_limit")
            lines.append(Line("score:"+k, scores[k], scores[k]+delta))
            scores[k] += delta
    elif data.get("lower"):
        return refuse("dock_choices", terms=instruction("choose", item))
    if not call.confirmed:
        return accounts.preview(call, data, [(row, lines)])
    if choices:
        lines = lines[1:] + learn(tx, n, choices)
    changes.save(tx, n, row, scores)
    settle(call, item, "grants", lines)
    return Outcome("done")


def pools(call, count, sides, edge, *, cost=False):
    throws = [call.dice(count, sides) for _ in range(1 + abs(edge))]
    if cost and sides == 100:  # PSG 17. A percentile price can be zero.
        throws = [[die % 100 for die in pool] for pool in throws]
    return throws, (min if (edge > 0) == cost else max)(map(sum, throws))


def quote(call, data):
    tx, n = call.tx, call.character
    book = content().downtime
    port = next((p for p in book["ports"] if p["name"].casefold() == data["port"].strip().casefold()), None)
    if not port:
        return refuse("dock_ports", names=", ".join(p["name"] for p in book["ports"]))
    if project(tx, n, track="leave:"):
        return refuse("dock_pending")
    throws, units = pools(call, port["dice"], port["sides"], data["edge"], cost=True)
    item = dict(name=port["name"], port=port, subject=book["save"], throws=throws, cost=units*port["rate"])
    last = tx.execute("SELECT reason FROM events WHERE kind='booking' AND character_id=? "
                      "ORDER BY event_id DESC LIMIT 1", (n,)).fetchone()
    if last and last[0] == "cancel":
        item["replaces"] = True
    event = call.journal.event("port", n, lines=(note(instruction("quote", item)),))
    save(tx, n, event, "leave:", "quote", item)
    contracts.revise(tx, n)
    return Outcome("done")


def booking(call, item, move):
    tx, n = call.tx, call.character
    stage = None
    if move == "pay":
        values = accounts.account(tx, n)
        line = accounts.cash(values, -item["cost"], item["name"])
        if isinstance(line, Outcome):
            return line
        accounts.store(tx, n, values)
        stage = "check"
        lines = [line, note(instruction(stage, item))]
    else:
        lines = [note(render("dock_cancel", name=item["name"], cost=item["cost"]))]
    event = call.journal.event("booking", n, lines=tuple(lines), reason=move, follows=item["event"])
    save(tx, n, event, "leave:", stage, item)
    contracts.revise(tx, n)
    return Outcome("done")


def prepare(call, event, subject):
    item = project(call.tx, call.character, event=event)
    if not item or item["stage"] not in ("check", "service") or item["subject"] != subject.key:
        return refuse(settled(call.tx, call.character, event))
    return item


def resolve(call, row, roll, item):
    """Return the next stage and the facts to journal after writing the test version."""
    if item["stage"] == "service":
        if roll["critical"] and not roll["passed"]:
            roll["killed"] = True
            return "dead", [note(instruction("dead", item))]
        rule = item["service"]
        item.update(passed=roll["passed"], critical=roll["critical"])
        values = accounts.account(call.tx, call.character)
        old = values["response"]
        values["response"] = rule["career"]
        accounts.store(call.tx, call.character, values)
        lines = learn(call.tx, call.character, rule["fixed"])
        if len(lines) < len(rule["fixed"]) or rule["career"] in (old, row["career"]):
            lines.append(note(render("dock_duplicate")))
        lines.extend([Line("response", old, rule["career"]),
                      note(render("dock_fixed", skills=names(rule["fixed"]), career=rule["career"])),
                      note(instruction("choose", item))])
        return "choose", lines
    if not roll["passed"]:
        if not roll["critical"]:
            row["stress"] = row["minimum"]
        text = render("dock_fail_critical" if roll["critical"] else "dock_fail", floor=row["minimum"])
        cost = render("dock_charged" if roll["automatic"] else "dock_manual_cost", n=content().rules["stress_gain"])
        return None, [note(text + " " + cost + (render("dock_panic") if roll["critical"] else ""))]
    item["at_save"] = row["stress"]
    item["available"] = row["stress"] - row["minimum"]
    row["stress"] = row["minimum"]
    p = item["port"]
    if not p["convert"] or roll["critical"] or not item["at_save"]:
        return award(item, p["convert"] * p["die"] if p["convert"] else item["at_save"])
    return "pool", [note(instruction("pool", item))]


def award(item, limit):
    item["above"] = min(item["available"], limit)
    item["current"] = min(item["at_save"], limit)
    if item["above"] != item["current"]:
        return "basis", [note(instruction("basis", item))]
    item["left"] = item["above"]
    if not item["left"]:
        return None, [note(render("dock_none"))]
    return "split", [note(instruction("split", item))]


def choose_basis(call, data):
    item = project(call.tx, call.character, event=data["event"])
    basis = data["move"]
    if not item or item["stage"] != "basis" or basis not in ("above", "current"):
        return refuse("dock_stale")
    if "operation" in data and results.recorded_test(call.tx, item["test"]).campaign != call.campaign:
        return refuse("dock_stale")
    item["basis"], item["left"] = basis, item[basis]
    stage = "split" if item["left"] else None
    lines = [note(render("dock_chosen", choice=render("dock_" + basis, n=item["left"]))),
             note(instruction(stage, item) if stage else render("dock_none"))]
    settle(call, item, data.get("operation", "basis"), lines, stage, reason=basis)
    contracts.revise(call.tx, call.character)
    return Outcome("done")


def record(call, test, version, item, stage, lines):
    event = call.journal.event("downtime", call.character, lines=tuple(lines), follows=item["event"], reads=(Version("test", test, version),))
    item["test"] = test
    save(call.tx, call.character, event, item["track"], stage, item)


def settle(call, item, kind, lines, stage=None, *, reason=""):
    test = results.recorded_test(call.tx, item["test"])
    event = call.journal.event(kind, call.character, lines=tuple(lines), reason=reason,
                               follows=item["event"] if kind in ("conversion", "basis", "ruling") else None,
                               reads=(Version("test", test.id, test.version),))
    save(call.tx, call.character, event, item["track"], stage, item)


def convert(call, item, edge):
    if "at_save" not in item:
        # A pre-choice pool was offered only after a real Stress reduction.
        original = results.recorded_test(call.tx, item["test"]).history[0].record
        item["at_save"] = next(old for k, old, new in original["changes"] if k == "stress")
    p = item["port"]
    edge = int(p["plus"] or edge > 0) - int(edge < 0)
    throws, amount = pools(call, p["convert"], p["die"], edge)
    stage, lines = award(item, amount)
    lines.insert(0, note(render("dock_converted", dice=dice_text(throws, amount))))
    settle(call, item, "conversion", lines, stage)
    contracts.revise(call.tx, call.character)
    return Outcome("done")


def allocate(call, data):
    from moshbot import changes
    tx, n = call.tx, call.character
    item = project(tx, n, track="leave:")
    if not item or item["stage"] != "split":
        return refuse("dock_stale")
    k = next((k for k, label in content().saves.items() if data["save"].casefold() in (k, label.casefold())), None)
    amount = data.get("amount") if data.get("amount") is not None else item["left"]
    if not k or not 0 < amount <= item["left"]:
        return refuse("dock_choices", terms=instruction("split", item))
    row, scores = sheet.sheet(tx, n), sheet.scores(tx, n)
    if k not in scores or scores[k]+amount > sheet.SCORE_LIMIT:
        return refuse("roll_limit")
    lines = [Line("score:"+k, scores[k], scores[k]+amount)]
    item["left"] -= amount
    stage = "split" if item["left"] else None
    lines.append(note(instruction(stage, item) if stage else render("dock_done")))
    if not call.confirmed:
        return accounts.preview(call, data, [(row, lines)])
    scores[k] += amount
    changes.save(tx, n, row, scores)
    settle(call, item, "allocation", lines, stage)
    return Outcome("done")
