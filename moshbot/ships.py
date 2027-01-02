"""Campaign ships. SBT 4–7, 35. Recheck membership and the manifest under the action lock."""
import json

from engine.storage.channel_links import linked_channel, linked_to_campaign
from engine.table import audience, contracts as c, results, shown_ids, waiting_feed
from engine.table.changes import valid_name
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_mentions, escape_typed as escape

from moshbot import campaigns, cards, contract_log, contractors, crew, death, oxygen, rules, upkeep
from moshbot.content import content
from moshbot.ship_content import LIMITS

READ = ("SELECT s.*, c.name,c.owner,c.revision FROM mosh_ships s JOIN characters c USING(character_id) ")
REASONS = ("sold", "lost", "abandoned", "other")
STATS = ("thrusters", "battle", "systems")
FIELDS = {k: LIMITS[k] for k in (*STATS, "battle_base", "jump", "class", "hull", "fuel", "hardpoints",
                               "cryopods", "escape_pods")}
FIELDS.update(max_hull=9, mdmg=999999999, max_fuel=9999, cores=9999, crew_capacity=99999,
              upgrade_slots=99, others=99999)
membership = contractors.membership


def field_name(field):
    if field in ("max_hull", "max_fuel"):
        return render("ship_label_" + field)
    return field.replace("_", " ")


def card(tx, n):
    return tx.execute(READ + "WHERE character_id=?", (n,)).fetchone()


def living(tx, cid, n, *, viewer=None):
    if not campaigns.player(tx, cid, n):
        return False
    last = tx.execute("SELECT test_id FROM mosh_deaths WHERE character_id=? ORDER BY event_id DESC LIMIT 1",
                      (n,)).fetchone()
    if last and last["test_id"] and viewer is not None and not results.readable(tx, last["test_id"], str(viewer), "private"):
        return True  # An unseen result cannot change the visible roster.
    return not last or death.revealed_effect(tx, last) != "dead"


def placements(tx, row):
    """Read both departures and the final roster from one ordered history.

    End releases all seats in its own request. Only earlier departures count.
    """
    placed, departures = set(), []
    for kind, n, at, passenger, move in tx.execute("""
            SELECT e.kind, e.character_id, e.created_at, json_extract(e.lines,'$[0].row'),
                   json_extract(e.lines,'$[0].asked')
            FROM events e LEFT JOIN events x ON x.campaign_id=e.campaign_id AND x.kind='campaign_ended'
            WHERE e.campaign_id=? AND (x.event_id IS NULL OR (e.event_id<x.event_id AND e.request!=x.request))
            AND ((e.character_id=? AND e.kind IN ('ship_crew','ship_retire')) OR e.kind IN ('leave','remove'))
            ORDER BY e.event_id""", (row["campaign_id"], row["character_id"])):
        if kind == "ship_retire":
            placed.clear()
        elif kind == "ship_crew":
            if move == "board":
                placed.add(passenger)
            elif move == "leave":
                placed.discard(passenger)
        elif n in placed:
            placed.remove(n)
            departures.append((n, contract_log.seconds(at)))
    return placed, departures


def archived_crew(tx, row):
    placed, _ = placements(tx, row)
    for n in sorted(placed):
        if person := tx.execute("SELECT name FROM characters WHERE character_id=?", (n,)).fetchone():
            yield n, person[0]


def aboard(tx, row, *, viewer=None):
    players, hires = {}, {}
    if row["status"] == "retired":
        return players, hires
    cid = row["campaign_id"]
    active = results.active(tx, cid)
    if active:
        passengers = tx.execute("SELECT character_id,name FROM mosh_ship_crew JOIN characters USING(character_id) "
                                "WHERE ship_id=? ORDER BY character_id", (row["character_id"],))
    else:
        passengers = archived_crew(tx, row)
    for n, name in passengers:
        if hire := contractors.card(tx, n):
            if contractors.status(hire) == "serving":
                hires[n] = name
        elif not active or living(tx, cid, n, viewer=viewer):
            players[n] = name
    return players, hires


def headcount(row, players, hires):
    return len(players) + len(hires) + row["others"]


def authority(tx, row, user):
    cid = row["campaign_id"]
    if audience.is_gm(tx, cid, user):
        return "warden"
    if not results.active(tx, cid):
        return "member" if str(user) == row["owner"] else None
    if audience.role(tx, cid, user):
        seat = campaigns.seat_for(tx, cid, user)
        return "crew" if seat and seat.character_id in aboard(tx, row)[0] else "member"


def unavailable(tx, channel, actor, row=None, *, campaign=None):
    if not content().ships:
        return Msg("ship_off")
    cid = row["campaign_id"] if row else campaign
    if cid and not results.active(tx, cid):
        if row and authority(tx, row, actor):
            return Msg("ship_archive", campaign=cid)
        if audience.is_gm(tx, cid, actor) or tx.execute(
                "SELECT 1 FROM campaign_cast WHERE campaign_id=? AND user_id=?", (cid, str(actor))).fetchone():
            if not tx.execute("SELECT 1 FROM mosh_ships WHERE campaign_id=?", (cid,)).fetchone():
                return Msg("ship_empty_archive")
            return Msg("ship_closed")
        return Msg("ship_members")
    link = linked_channel(tx, channel) if channel else None
    if link and not audience.role(tx, link[0], actor):
        return Msg("ship_members")
    return Msg("ship_place")


def redirect(tx, n, user, channel):
    if n and (row := card(tx, n)):
        if content().ships and membership(tx, channel, user) == row["campaign_id"] and authority(tx, row, user):
            return Msg("ship_only", ship=n)
        return unavailable(tx, channel, user, row)


def effect(total):
    rows = content().ships["megadamage"]
    return rows[min(total, len(rows)-1)]


def effect_text(item, *, preview=False):
    text = item["name"] + " · " + item["effect"]
    if preview and item.get("code") == "destroyed":
        pool = item["dice"]
        text += "\n" + render("ship_evacuation", dice=expression(pool), unit=pool["unit"])
    if "smoke" in item:
        hazard = content().care["hazards"][item["smoke"]]
        text += "\n" + render("ship_smoke", sides=hazard["sides"], save=content().saves[hazard["save"]])
    return text


def state(row):
    if row["status"] == "retired":
        return render("ship_retired", reason=row["retired_reason"])
    if content().ships and effect(row["mdmg"]).get("code") == "destroyed":
        return render("ship_destroyed")
    return ""


def blocked(tx, row, move, role, data, key=None):
    from moshbot import economy, engagements, enemies
    n = row["character_id"]
    end = move == "engage" and data.get("operation") == "end"
    if move in ("move", "engage") and not enemies.settings():
        return Msg("battle_off")
    if move == "damage" and role == "warden" and data.get("hit_test"):
        from moshbot import ship_hits
        if why := ship_hits.check_request(tx, data):
            return Msg(why)
    correcting = move == "damage" and data.get("hit_test") and data.get("reading") == "void"
    if not end and not correcting and (row["status"] == "retired" or state(row) and move not in ("adjust", "retire", "import", "distress")):
        return Msg("ship_inactive", state=state(row))
    if why := economy.blocked(tx, row, move, role, data, key):
        return why
    if (move in ("issue", "repair") or data.get("purpose")) and not upkeep.installed():
        return Msg("ship_no_upkeep")
    if move == "repair":
        from moshbot import repairs
        item = repairs.selected(tx, n, data.get("entry"))
        if data.get("covered") and item and item["kind"] == "minor" and data.get("target") in (None, "issue"):
            return Msg("eco_major")
        if role == "crew" and not repairs.targets(upkeep.effective(tx, row), role):
            return Msg("ship_no_minor", ship=n)
        if role != "warden" and (data.get("covered") or data.get("target") not in (None, "issue")
                                 or item and item["kind"] != "minor"):
            return Msg("ship_warden_repair", ship=n)
    if role != "warden":
        if move not in ("check", "fuel", "set", "repair", "move", "crew", "fit", "outcome", "distress"):
            return Msg("refuse_gm")
        if any(data.get(k) is not None for k in ("helper", "others", "winner")):
            return Msg("refuse_gm")
        if move != "crew" and role != "crew":
            return Msg("ship_board", ship=n)
    if move == "retire":
        if why := engagements.removal(tx, n):
            return why
        if data.get("reason") not in (None, *REASONS):
            return Msg("battle_crew_reason")
    if move == "check":
        if data.get("purpose") and key and key != "systems":
            return Msg("ship_purpose", ship=n, purpose=data["purpose"])
        return engagements.check_block(tx, row, key, data, False)
    if move == "move" and not data.get("winner"):
        fight = engagements.current(tx, n)
        if not fight:
            return Msg("battle_closed")
        seal = engagements.movement(tx, fight)
        if why := engagements.blocked_motion(tx, fight, seal):
            return why
        if not seal or seal["status"] != "sealed":
            return Msg("battle_movement" if seal else "battle_seal_first")
    if move == "engage":
        op = data.get("operation")
        fight = engagements.current(tx, n)
        if op == "open" and fight:
            return Msg("battle_busy")
        if op in ("range", "end") and not fight:
            return Msg("battle_closed")


def scope(tx, request):
    action, cid, actor = request.action, request.campaign, request.actor
    n = action.character
    row = card(tx, n)
    check = action.kind == "start_test"
    subject = action.data.get("subject")
    if check and (not isinstance(subject, dict) or subject.get("kind") != "ship"):
        why = redirect(tx, n, actor, request.channel)
        campaigns.deny(why.code, **why.params)
    if (not content().ships or not row or not cid or row["campaign_id"] != cid or request.in_place
            or action.test or action.contest or membership(tx, request.channel, actor) != cid):
        why = unavailable(tx, request.channel, actor, row)
        campaigns.deny(why.code, **why.params)
    role = authority(tx, row, actor)
    data = action.data["options" if check else "data"]
    move = "check" if check else data["move"]
    if why := blocked(tx, row, move, role, data, subject["key"] if check else None):
        if why.code == "ship_board":
            seat = campaigns.seat_for(tx, cid, actor)
            if not seat or not living(tx, cid, seat.character_id):
                campaigns.deny("ship_living")
        campaigns.deny(why.code, **why.params)
    purpose = data.get("purpose") if check else None
    optional = ()
    if check:
        required = (c.EventPermit("ship_inspection", n),) if purpose else ()
        return c.EventScope("anyone", required, (c.EventPermit("maneuver", n),), may=audience.MEMBER, versions=(c.TestPermit(),), record_campaign=True)
    if move in ("damage", "distress"):
        optional = tuple(c.EventPermit("call", p) for p in aboard(tx, row)[0])
    if move == "crew":
        seat = campaigns.seat_for(tx, cid, actor)
        old = berth(tx, data.get("sheet") or data.get("card") or (seat and seat.character_id))
        if old and old["campaign_id"] == cid and old["character_id"] != n:
            optional = (c.EventPermit("ship_crew", old["character_id"]),)
    return c.EventScope("anyone", (c.EventPermit("ship_" + move, n),), optional,
                        may=audience.MEMBER, record_campaign=True)


def new(call, data):
    if not content().ships:
        return refuse("ship_off")
    cid = data["campaign"]
    if membership(call.tx, call.channel, call.actor) != cid or not audience.is_gm(call.tx, cid, call.actor):
        return refuse("refuse_gm")
    if call.action.kind == "manifest":
        from moshbot import manifest  # Uses the typed ship initializer below.
        return manifest.propose(call, data)
    name = data["name"]
    if not valid_name(name) or not cards.valid_text(name, 70) or any(
            not cards.valid_text(data[k] or "", size) for k, size in (("make", 32), ("model", 32), ("captain", 70))):
        return refuse("ship_text")
    model = (data["model"] or "").strip()
    profile = next((p for p in content().ships["list"] if p["name"].casefold() == model.casefold()), None)
    if profile:
        if any(data[k] is not None for k in (*STATS, "make", "jump", "class", "hull", "crew")):
            return refuse("ship_mixed")
        if data["fuel"] is not None and data["fuel"] > profile["fuel"]:
            return refuse("ship_range", field="fuel", maximum=profile["fuel"])
    else:
        if any(data[k] is None for k in STATS):
            return refuse("ship_custom")
        profile = {k: data.get(k) or 0 for k in LIMITS}
        profile.update(make=data["make"] or "", model=model, name="", battle_base=data["battle"],
                       output=0, needs_weapon=True, weapons=[], installed=[], note="")
    p = profile
    fuel = p["fuel"] if data["fuel"] is None else data["fuel"]
    source = "list" if p["name"] else "custom"
    text = render("ship_start", name=escape(name), kind=" ".join(filter(None, (source, escape(model)))), fuel=fuel,
                  maximum=p["fuel"], cores=data["cores"], thrusters=p["thrusters"], battle=p["battle"],
                  systems=p["systems"], hull=p["hull"], capacity=capacity(p["crew"]))
    if source == "custom":
        text += "\n" + render("ship_typed")
    if not call.confirmed:
        from moshbot import repairs
        condition = repairs.start_text(data.get("condition") is False)
        shown = dict(profile=p, fuel=fuel, text=text, condition=condition)
        return Outcome("needs", need=Need(("ship_new",), text + "\n" + condition, shown))
    return c.start_sheet(call, name, "ship", limit=100)


def capacity(n):
    """Zero is how a typed ship without a stated capacity is stored. It never warns about crowding."""
    return render("ship_capacity_set", n=n) if n else render("ship_capacity_unset")


def make_model(profile):
    return " ".join(filter(None, (profile["make"], profile["model"] if profile["name"] else "")))


def expression(pool):
    return f'{pool["dice"]}d{pool["sides"]}' if isinstance(pool, dict) else str(pool)


def start(call, name):
    if call.action.kind not in ("ship_new", "manifest") or not call.confirmed:
        return refuse("ship_place")
    data, n, shown = call.action.data["data"], call.character, call.confirmed.need.shown
    if call.action.kind == "manifest":
        from moshbot import manifest  # Typed ship with additional manifest fields.
        p = manifest.profile(shown["record"])
        data = dict(data, cores=p["cores"], captain=p["captain"])
        fuel = p["fuel"]
    else:
        p = shown["profile"]
        fuel = shown["fuel"]
    call.tx.execute("INSERT INTO mosh_ships(character_id,campaign_id,model,make,source,jump,class,thrusters,battle,"
                    "battle_base,systems,hull,max_hull,output,needs_weapon,fuel,max_fuel,cores,crew_capacity,"
                    "cryopods,escape_pods,hardpoints,upgrade_slots,captain,notes) VALUES(" + ",".join("?"*25) + ")",
                    (n, data["campaign"], p["name"] or p["model"], make_model(p), "list" if p["name"] else "custom",
                     p["jump"], p["class"], p["thrusters"], p["battle"], p["battle_base"], p["systems"], p["hull"],
                     p["hull"], expression(p["output"]), p["needs_weapon"], fuel, p["fuel"], data["cores"],
                     p["crew"], p["cryopods"], p["escape_pods"], p["hardpoints"], p["upgrades"], data["captain"] or "",
                     p["note"]))
    entries = [("weapon", w["name"], w["bonus"]) for w in p["weapons"]]
    entries.extend(("upgrade", item, 0) for item in p["installed"])
    call.tx.executemany("INSERT INTO mosh_ship_items(character_id,kind,name,bonus) VALUES(?,?,?,?)",
                        [(n, *item) for item in entries])
    if call.action.kind == "manifest":
        manifest.complete(call, shown["record"])
    from moshbot import repairs
    lines, opened = [shown["text"]], []
    if state(card(call.tx, n)):
        lines.append(render("ship_unrolled"))
    elif not upkeep.installed():
        lines.append(render("ship_manual_start"))
    elif call.action.kind == "manifest" or data.get("condition") is False:
        lines.append(render("ship_start_later", ship=n))
    else:
        opened = repairs.starting(call, card(call.tx, n), lines)
    event = call.journal.event("ship_new", n, lines=(Line("ship", None, "\n".join(lines)),))
    repairs.save(call, event, opened)
    return sheet_done(n)


def items(tx, n, kind):
    return [escape(name) + (f" +{bonus}" if bonus else "") for name, bonus in tx.execute(
        "SELECT name,bonus FROM mosh_ship_items WHERE character_id=? AND kind=? ORDER BY item_id", (n, kind))]


def berth(tx, n):
    return tx.execute(READ + "JOIN mosh_ship_crew b ON b.ship_id=s.character_id WHERE b.character_id=?", (n,)).fetchone()


def names(group, show=escape):
    return ", ".join(f"#{n} {show(name)}" for n, name in group.items())


def hire_list(saved):
    show = escape if saved.get("raw_passengers") else escape_mentions
    return show(saved["hires"])


def passenger_list(saved):
    return ", ".join(f"#{n} {name}" for n, name in crew.passenger_names(saved))


def board(call, row, data):
    tx, cid, ship, actor = call.tx, call.campaign, call.character, call.actor
    gm = authority(tx, row, actor) == "warden"
    sheet, hire, others = data["sheet"], data["card"], data["others"]
    if sum(x is not None for x in (sheet, hire, others)) > 1:
        return refuse("ship_target")
    if others is not None:
        if not gm:
            return refuse("refuse_gm")
        if data["operation"] == "leave" and others:
            return refuse("ship_others")
        tx.execute("UPDATE mosh_ships SET others=? WHERE character_id=?", (others, ship))
        return render("ship_count", old=row["others"], new=others)
    if hire:
        card_row = contractors.card(tx, hire)
        if (not card_row or card_row["campaign_id"] != cid or contractors.status(card_row) != "serving"
                or not gm and actor not in (card_row["owner"], card_row["controller"])):
            return refuse("ship_hire")
        n = hire
    else:
        seat = campaigns.seat_for(tx, cid, actor)
        n = sheet or (seat and seat.character_id)
        if not n or not living(tx, cid, n) or not gm and campaigns.player(tx, cid, n) != actor:
            return refuse("ship_target")
    old = berth(tx, n)
    same = old and old["character_id"] == ship
    leave = data["operation"] == "leave"
    if bool(same) != leave:
        return refuse("ship_already" if same else "ship_absent")
    label = escape(tx.execute("SELECT name FROM characters WHERE character_id=?", (n,)).fetchone()[0])
    text = render("ship_leave" if leave else "ship_join", n=n, name=label, ship=title(row))
    if old and not same and old["campaign_id"] == cid:
        text = render("ship_move", n=n, name=label, old=title(old), ship=title(row))
        if not hire:
            text += upkeep.affected(tx, old, passengers=[n], closing=True)
        departure(call, old, n, text)
    if not hire:
        text += upkeep.affected(tx, row, passengers=[n], closing=leave)
    event = record(call, row, "crew", text, passenger=n, operation=data["operation"])
    tx.execute("DELETE FROM mosh_ship_crew WHERE character_id=?", (n,))
    if not leave:
        tx.execute("INSERT INTO mosh_ship_crew(character_id,ship_id,event_id) VALUES(?,?,?)", (n, ship, event))
    return Outcome("done")


def departure(call, old, n, text):
    call.journal.event("ship_crew", old["character_id"], lines=(Line("ship", None, text, row=n, asked="leave"),))
    c.revise(call.tx, old["character_id"])


def record(call, row, kind, text, *, passenger=None, operation=None):
    c.revise(call.tx, call.character)
    return call.journal.event("ship_" + kind, call.character,
                              lines=(Line("ship", None, text, row=passenger, asked=operation),))


def change(call, data):
    from moshbot import bankruptcy, economy, engagements, fittings, repairs, ship_hits, ship_moves
    row = card(call.tx, call.character)
    move = data["move"]
    if "hit_test" in data:
        return ship_hits.apply(call, row, data)
    if move != "outcome" and "quoted" in data and data["quoted"] != row["revision"]:
        return refuse("eco_stale" if move == "fit" else "ship_reselect")
    handler = dict(fit=fittings.fit, distress=economy.distress, outcome=bankruptcy.choose,
                   engage=engagements.engage, move=engagements.declare, crew=board, issue=repairs.issue,
                   repair=repairs.repair, set=ship_moves.set_fields, damage=ship_moves.damage, fuel=ship_moves.fuel,
                   adjust=ship_moves.adjust, retire=ship_moves.retire)[move]
    text = handler(call, row, data)
    if isinstance(text, Outcome):
        return text
    record(call, row, move, text)
    return Outcome("done")


def title(row, *, plain=False):
    show = str if plain else escape
    level = ("0", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX")[row["class"]]
    return f'#{row["character_id"]} {show(row["name"])} · J{row["jump"]}C-{level} {show(row["model"])}'.strip()


def summary(row):
    return " · ".join(filter(None, (title(row), state(row), render("ship_summary", **values(row)))))


def values(row):
    return {k: row[k] for k in FIELDS}


def receipts(tx, events, place):
    for key in reversed(events):
        event = tx.execute("SELECT * FROM events WHERE event_id=? AND kind GLOB 'ship_*'", (key,)).fetchone()
        if event:
            return (render("ship_signed", ship=event["character_id"], actor=event["actor"], when=event["created_at"],
                           body=receipt_body(tx, event)),)


def receipt_body(tx, event):
    line = json.loads(event["lines"])[0]
    body = line["new"]
    if event["kind"] == "ship_engage" and line["asked"] == "end":
        count = tx.execute("SELECT count(*) FROM mosh_ship_hits JOIN mosh_engagements USING(open_event) "
                           "WHERE end_event=? AND status='pending'", (event["event_id"],)).fetchone()[0]
        if count and results.active(tx, event["campaign_id"]):
            body += "\n" + render("battle_left", count=count)
    if event["kind"] == "ship_move" and results.active(tx, event["campaign_id"]):
        from moshbot import engagements
        if prompt := engagements.instructions(tx, event["event_id"]):
            body += "\n" + prompt
    return body


def history(tx, row):
    n, cid = row["character_id"], row["campaign_id"]
    entries = []
    for event in tx.execute("SELECT * FROM events WHERE (character_id=? AND kind GLOB 'ship_*') OR "
                            "(campaign_id=? AND kind='campaign_ended') ORDER BY event_id DESC", (n, cid)):
        at = contract_log.seconds(event["created_at"])
        if event["kind"] == "campaign_ended":
            body = render("ship_end")
        else:
            body = receipt_body(tx, event)
            if event["kind"] in ("ship_engage", "ship_move"):
                body = "\n".join(line for line in body.splitlines() if "/ship" not in line and "↳" not in line)
            if event["kind"] in ("ship_crew", "ship_retire"):
                body = escape_mentions(body)  # old passenger names, never the owner tags in damage reports
            if event["kind"] not in ("ship_set", "ship_import"):
                body = upkeep.archived(body, damage=event["kind"] == "ship_damage")
            if event["kind"] == "ship_damage":
                for target, snapshot in tx.execute(
                        "SELECT q.character_id,q.snapshot FROM question_records q JOIN events e USING(event_id) "
                        "WHERE e.request=? AND q.kind='crew_check' ORDER BY q.question_id", (event["request"],)):
                    body += "\n" + render("ship_facts", save=json.loads(snapshot)["label"], n=target)
        entries.append((at, render("ship_signed", ship=n, actor=event["actor"], when=at, body=body)))
    _, departures = placements(tx, row)
    for target, at in departures:
        entries.append((at, render("ship_left_cast", sheet=target, when=at)))
    for key, at in tx.execute("SELECT test_id,created_at FROM tests WHERE character_id=? AND visibility='public' "
                              "ORDER BY test_id DESC", (n,)):
        test = results.recorded_test(tx, key)
        saved = test.history[0].record
        text = f"#{test.shown} {test.label} · {rules.verdict(saved)} · <@{test.roller}>"
        for detail in (*saved.get("decision", ()), *saved["reminders"]):
            text += "\n" + escape_mentions(detail)
        if saved.get("unlisted"):
            text += "\n" + saved["unlisted"]
        if saved.get("crew"):
            text += "\n" + "\n".join(crew.status_lines(tx, test, saved["crew"][0], history=True))
        elif saved["passengers"]:
            text += "\n" + passenger_list(saved)
        if saved["hires"]:
            text += "\n" + render("ship_exempt", cards=hire_list(saved))
        entries.append((contract_log.seconds(at), text))
    return [part for _, entry in sorted(entries, key=lambda pair: -pair[0])
            for part in (entry[i:i+1200] for i in range(0, len(entry), 1200))]


def campaign_supply(tx, cid):
    if content().care:
        return oxygen.current(tx, cid)[1].get("oxygen")


def page(tx, row, user, place):
    cid, n = row["campaign_id"], row["character_id"]
    from moshbot import economy, fittings
    role = authority(tx, row, user)
    active = results.active(tx, cid)
    players, hires = aboard(tx, row, viewer=user)
    row = upkeep.effective(tx, row)
    count = headcount(row, players, hires)
    lines = [escape(row["make"]), state(row), render("ship_stats", **values(row)), render("ship_summary", **values(row))]
    if content().ships:
        tracker = effect_text(effect(row["mdmg"]))
        if row["issues"]:
            tracker = render("ship_tracker", effect=tracker) if row["mdmg"] else render("ship_no_tracker")
        lines.append(tracker)
        from moshbot import engagements
        if fight := engagements.current(tx, n):
            lines.append(engagements.summary(tx, fight))
            if active and role:
                lines.append(engagements.next_step(tx, fight, engagements.movement(tx, fight)))
    if row["base"]["crew_capacity"]:
        lines.append(render("ship_capacity", count=count, **dict(values(row), crew_capacity=upkeep.capacity(row))))
        if count > row["upper"]:
            lines.append(render("ship_crowded"))
    else:
        lines.append(render("ship_capacity_none", count=count, **values(row)))
    if players:
        lines.append(names(players))
    if hires:
        lines.append(render("ship_contractors", roster=names(hires)))
    if row["others"]:
        lines.append(render("ship_other_people", n=row["others"]))
    if air := campaign_supply(tx, cid):
        lines.append(oxygen.summary(air))
    for kind, maximum in (("weapon", "hardpoints"), ("upgrade", "upgrade_slots")):
        installed = items(tx, n, kind)
        lines.append(" ".join(filter(None, (render("ship_equipment", kind=kind.capitalize(), count=len(installed),
                                                   maximum=row[maximum]), ", ".join(installed)))))
    lines.extend(fittings.notes(tx, n))
    lines.extend(economy.manifest(tx, row, role == "warden"))
    lines.append(render("ship_on" if row["transponder"] else "ship_offline"))
    for key in ("captain", "cargo", "notes"):
        if row[key]:
            lines.append(key.capitalize() + " · " + escape(row[key]))
    if wear := upkeep.manifest(tx, row, role):
        lines.extend([render("ship_repairs"), *wear])
    blocker = engagements.removal(tx, n) if content().ships and active and role == "warden" else None
    if not content().ships or not active or not role:
        footer = unavailable(tx, None, user, row)
        if not active and role == "warden" and (why := engagements.removal(tx, n)):
            footer = str(why)
    elif state(row):
        footer = render("ship_correct", ship=n) if role == "warden" and row["status"] == "active" else ""
        if blocker:
            footer = render("battle_correct_ship", ship=n) + " " + str(blocker)
    else:
        footer = render("ship_commands", ship=n) if role in ("warden", "crew") else ""
        if role == "warden":
            footer += render("ship_manage", ship=n) if not blocker else " " + str(blocker)
        elif role == "crew":
            footer += render("ship_ashore", ship=n)
        elif (seat := campaigns.seat_for(tx, cid, user)) and living(tx, cid, seat.character_id):
            footer = render("ship_board", ship=n)
    parts = (contractors.section("history", render("ship_history"), history(tx, row)),)
    return c.Page(title(row), (), tuple(filter(None, lines)), footer, (), parts)


def waiting(tx, cid):
    for test, slot in tx.execute("SELECT DISTINCT o.test_id,o.slot FROM mosh_offers o JOIN tests t USING(test_id) "
                                 "WHERE t.subject='ship' AND t.campaign_id=? "
                                 "AND o.status='open' ORDER BY o.test_id", (cid,)):
        roll = results.recorded_test(tx, test)
        linked = linked_to_campaign(tx, roll.channel, cid)
        title = render("ship_wait" if linked else "ship_relink", roll=roll.shown, channel=roll.channel)
        effect = next(item for item in crew.effects(roll) if item["slot"] == slot)
        shares = list(crew.passenger_lines(tx, roll, effect, results.active(tx, roll.campaign), only_open=True))
        if shares:
            people, lines = zip(*shares)
            name = render("ship_wait_group", n=len(lines)) if len(lines) > 1 else None
            menu = render("ship_wait_group_menu" if name else "ship_wait_menu", n=len(lines),
                          roll=roll.shown, channel=roll.channel)
            yield waiting_feed.on_roll(tx, roll, "\n".join((title, *lines)), key=f"offer:{test}:{slot}", name=name,
                                       menu_people=people, menu_text=menu)


def open_calls(tx, cid):
    offers, = tx.execute("SELECT count(*) FROM (SELECT DISTINCT o.test_id,o.slot FROM mosh_offers o "
                         "JOIN tests t USING(test_id) WHERE t.subject='ship' AND t.campaign_id=? "
                         "AND o.status='open')", (cid,)).fetchone()
    calls, = tx.execute("SELECT count(*) FROM question_records WHERE campaign_id=? AND kind='crew_check' "
                        "AND status='open'", (cid,)).fetchone()
    return render("ship_open_calls", offers=offers, calls=calls) if offers or calls else ""


def lapsed(tx, cid):
    return tx.execute("SELECT 1 FROM mosh_offers JOIN tests USING(test_id) WHERE campaign_id=? "
                      "AND subject='ship' AND mosh_offers.status='left' LIMIT 1", (cid,)).fetchone()


def departure_offers(tx, cid, sheet, *, released=False):
    # The public hook runs after release. Exclude earlier memberships of the same sheet.
    joined = tx.execute("SELECT created_at FROM events WHERE campaign_id=? AND character_id=? AND kind='join' "
                        "ORDER BY event_id DESC LIMIT 1", (cid, sheet)).fetchone() if released else None
    since = contract_log.seconds(joined[0]) if joined else 0
    rows = tx.execute("""
        SELECT DISTINCT t.test_id,t.created_at FROM mosh_offers o JOIN tests t USING(test_id)
        WHERE t.campaign_id=? AND o.character_id=? AND t.subject='ship' AND o.status=?
        ORDER BY t.test_id""", (cid, sheet, "left" if released else "open"))
    rolls = [n for n, at in rows if contract_log.seconds(at) >= since]
    if not rolls:
        return ""
    shown = shown_ids.shown_many(tx, rolls)
    return render("ship_left_offers" if released else "ship_leave_offers", sheet=sheet,
                  rolls=", ".join("#" + shown[n] for n in rolls))


def warning(tx, cid, leaving):
    if leaving is None:
        from moshbot import bankruptcy, engagements
        lines = [bankruptcy.ending(tx, cid), engagements.ending(tx, cid), open_calls(tx, cid), *upkeep.ending(tx, cid)]
        if tx.execute("SELECT 1 FROM mosh_ships WHERE campaign_id=?", (cid,)).fetchone():
            lines.insert(0, render("ship_ending", campaign=cid))
        return "\n".join(filter(None, lines))
    elif seat := campaigns.seat_for(tx, cid, leaving):
        lines = [departure_offers(tx, cid, seat.character_id)]
        if (row := berth(tx, seat.character_id)) and row["campaign_id"] == cid:
            lines.append(render("ship_depart", ship=title(row)) + upkeep.affected(
                tx, row, passengers=[seat.character_id], closing=True))
        return "\n".join(filter(None, lines))
    return ""

