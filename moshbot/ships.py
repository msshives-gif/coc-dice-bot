"""Campaign ships. SBT 4–7, 35. Recheck membership and the manifest under the action lock."""
from dataclasses import replace
import json

from engine.table import pings
from engine.storage.channel_links import linked_channel, linked_to_campaign
from engine.table import audience, contracts as c, results
from engine.table.changes import valid_name
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.records import Need, Outcome, Section
from engine.text import limits
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_mentions, escape_typed as escape

from moshbot import campaigns, cards, contract_log, contractors, crew, death, oxygen, rules, upkeep
from moshbot.content import content
from moshbot.ship_content import LIMITS

READ = ("SELECT s.*, c.name,c.owner,c.revision FROM mosh_ships s JOIN characters c USING(character_id) ")
STATS = ("thrusters", "battle", "systems")
FIELDS = {k: LIMITS[k] for k in (*STATS, "battle_base", "jump", "class", "hull", "fuel", "hardpoints",
                               "cryopods", "escape_pods")}
FIELDS.update(max_hull=9, mdmg=999999999, max_fuel=9999, cores=9999, crew_capacity=99999,
              upgrade_slots=99, others=99999)
membership = contractors.membership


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


def effect_text(item):
    text = item["name"] + " · " + item["effect"]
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
    if row["status"] == "retired" or state(row) and move not in ("adjust", "retire", "import"):
        campaigns.deny("ship_inactive", state=state(row))
    purpose = data.get("purpose") if check else None
    if (move in ("issue", "repair") or purpose) and not upkeep.installed():
        campaigns.deny("ship_no_upkeep")
    if role != "warden":
        if move == "repair":
            from moshbot import repairs
            item = repairs.selected(tx, n, data.get("entry"))
            if data["target"] != "issue" or item and item["kind"] != "minor":
                campaigns.deny("refuse_gm")
        if move in ("check", "fuel", "set", "repair"):
            if role != "crew":
                seat = campaigns.seat_for(tx, cid, actor)
                if not seat or not living(tx, cid, seat.character_id):
                    campaigns.deny("ship_living")
                campaigns.deny("ship_board", ship=n)
            if data.get("name") is not None or data.get("helper") is not None:
                campaigns.deny("refuse_gm")
        elif move != "crew":
            campaigns.deny("refuse_gm")
    optional = ()
    if check:
        if purpose and subject["key"] != "systems":
            campaigns.deny("ship_purpose", ship=n, purpose=purpose)
        code = effect(row["mdmg"]).get("code")
        if subject["key"] == "thrusters" and code == "navigation_offline":
            campaigns.deny("ship_navigation")
        if subject["key"] == "battle" and (code == "weapons_offline" or
                                            row["source"] == "list" and not items(tx, n, "weapon")):
            campaigns.deny("ship_battle_block")
        required = (c.EventPermit("ship_inspection", n),) if purpose else ()
        return c.EventScope("anyone", required, may=audience.MEMBER, versions=(c.TestPermit(),), record_campaign=True)
    if move == "damage":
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
    from moshbot import repairs, ship_moves
    row = card(call.tx, call.character)
    move = data["move"]
    if "quoted" in data and data["quoted"] != row["revision"]:
        return refuse("ship_reselect")
    handler = dict(crew=board, issue=repairs.issue, repair=repairs.repair, set=ship_moves.set_fields, damage=ship_moves.damage, fuel=ship_moves.fuel,
                   adjust=ship_moves.adjust, retire=ship_moves.retire)[move]
    text = handler(call, row, data)
    if isinstance(text, Outcome):
        return text
    record(call, row, move, text)
    return Outcome("done")


def roll(call, subject, options):
    from moshbot import repairs, sheet
    row = upkeep.effective(call.tx, card(call.tx, call.character))
    players, hires = aboard(call.tx, row)
    key = subject.key
    if key not in STATS or options.get("secret"):
        return refuse("ship_only", ship=call.character)
    helper, selected = options["helper"], options["skill"]
    target, decision, reminders = row[key], [], []
    if key == "battle" and row["source"] == "custom":
        decision.append(render("ship_typed"))
    personal = options.get("helper_effects")
    if selected or helper or personal is not None:
        invalid = refuse("ship_skill", ship=call.character, subject=key)
        if not selected:
            return invalid
        if authority(call.tx, row, call.actor) != "warden":
            helper = campaigns.seat_for(call.tx, call.campaign, call.actor).character_id
        if helper not in players:
            return invalid
        choice = sheet.roll_skill(call.tx, helper, selected, invalid=invalid)
        if isinstance(choice, Outcome):
            return choice
        skill, muted, effects = choice
        bonus = 0 if muted else skill["bonus"]
        target += bonus
        decision.append(render("ship_helper", sheet=helper, name=escape(players[helper]), skill=escape(skill["name"]),
                               bonus=bonus))
        if muted:
            decision.append(render("ship_suspended"))
        decision.append(render("ship_undecided" if personal is None else "ship_personal" if personal else "ship_whole"))
        reminders.extend(escape(note) for code, note in effects if code != "private")
    purpose = options.get("purpose")
    plus = options["advantage"]
    minus = upkeep.signs(row, key, purpose, decision, plus, options["disadvantage"])
    extra = list(upkeep.reminder_lines(row))
    reminders.extend(line for line in extra if not line.startswith("↳ "))
    decision.append(render("roll_cancelled") if plus and minus else "[+]" if plus else "[−]" if minus
                    else render("ship_plain"))
    test = call.journal.reserve("ship", subject.label, visibility="public")
    edge = int(plus) - int(minus)
    faces = [x % 100 for x in call.dice(1+abs(edge), 100)]
    reading = rules.check(faces, target, edge)
    reading.update(kind="ship", name=row["name"], target=target, edge=edge, faces=faces, reminders=reminders,
                   decision=decision, helper_effects=personal,
                   passengers=[[n, name] for n, name in players.items()], hires=names(hires, str), others=row["others"])
    if hints := [line for line in extra if line.startswith("↳ ")]:
        reading["hints"] = hints
    # Earlier records stored formatted labels. Mark raw text only where the distinction matters.
    if any(escape(name) != name for name in (*players.values(), *hires.values())):
        reading["raw_passengers"] = True
    if not reading["passed"]:
        stress = content().ships["rules"]["crew_stress"]
        if row["others"]:
            reading["unlisted"] = render("ship_extra_panic" if reading["critical"] else "ship_extra_stress",
                                         n=row["others"], stress=stress)
        amount = stress if call.rules.values["automatic_stress"] else 0
        if players and (amount or reading["critical"]):
            crew.ship_offer(call, test, reading, players, amount)
            # Keep the full order for redraws. The initial tag list is bounded below.
            reading["summon"] = list(dict.fromkeys(campaigns.player(call.tx, call.campaign, n) for n in players))
        if players and not amount:
            decision.append(render("ship_manual_stress"))
    if purpose:
        repairs.inspect(call, row, reading, purpose)
    call.journal.reading(test, reading, (), (), source="thrown")
    return Outcome("done", notify=pings.recipients(call.actor, waiting=reading.get("summon", ())))


def display(tx, test, result, size):
    saved = test.history[0].record
    post = cards.display(test, result.word, True, size=size)
    if size == "line":
        return post
    inspection = saved.get("inspection", [])
    row = card(tx, test.character)
    active = row and results.active(tx, test.campaign) and content().ships and not state(row)
    modifiers = [escape_mentions(line) for line in saved.get("decision", ())]
    reminders = saved["reminders"]
    if active:
        reminders = [*reminders, *saved.get("hints", ())]
    else:
        inspection = [upkeep.archived(s) for s in inspection]
    if sum(len(s)+1 for s in inspection) > 3600:
        inspection = [inspection[0], render("ship_inspect_long")]
    if sum(len(s)+1 for s in modifiers + reminders) <= limits.FIELD_VALUE:
        modifiers.extend(reminders)
    elif results.active(tx, test.campaign) and content().ships:
        modifiers.append(render("ship_reminders", ship=test.character))
    else:
        modifiers.append(render("ship_off" if results.active(tx, test.campaign) else "ship_end"))
    lines = []
    if saved.get("crew"):
        lines.extend(crew.status_lines(tx, test, saved["crew"][0]))
    elif saved["passengers"]:
        lines.append(passenger_list(saved))
    if saved["hires"]:
        lines.append(render("ship_exempt", cards=hire_list(saved)))
    if saved["others"]:
        lines.append(saved.get("unlisted") or render("ship_other_people", n=saved["others"]))
    if not lines:
        lines.append(render("ship_empty"))
    # One embed field is only 1024 characters. Keep complete lines in successive fields.
    chunks = [line[i:i+950] for line in lines for i in range(0, len(line), 950)]
    if sum(len(s)+1 for s in inspection + modifiers) > 3900:
        modifiers = [render("ship_reminders", ship=test.character) if results.active(tx, test.campaign)
                     else render("ship_end")]
    if sum(len(line)+1 for line in chunks + modifiers + inspection) > 4700:
        row = card(tx, test.character)
        if row and results.active(tx, test.campaign) and content().ships:
            chunks = [render("ship_long", ship=test.character)]
        else:
            chunks = [render("ship_off" if results.active(tx, test.campaign) else "ship_end")]
    pages = limits.pages(chunks, len(chunks), measure=lambda line: len(line)+1, limit=limits.FIELD_VALUE)
    sections = upkeep.sections(inspection, "ship_repairs") + upkeep.sections(modifiers, "ship_signs")
    users = saved.get("summon")
    if users:
        open_owners = {owner for _, owner in crew.open_shares(tx, test.campaign, test.id, saved["crew"][0]["slot"])}
        users = [user for user in users if user in open_owners]
    return replace(post, sections=sections + tuple(Section(render("ship_crew"), page) for page in pages),
                   content=summon(users))


SUMMONS = 50  # Keep the card short. Live delivery adds the remaining names and splits long posts.


def summon(users):
    if not users:
        return None
    shown = " ".join(f"<@{user}>" for user in users[:SUMMONS])
    return render("ship_summon", users=shown)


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
                           body=json.loads(event["lines"])[0]["new"]),)


def history(tx, row):
    n, cid = row["character_id"], row["campaign_id"]
    entries = []
    for event in tx.execute("SELECT * FROM events WHERE (character_id=? AND kind GLOB 'ship_*') OR "
                            "(campaign_id=? AND kind='campaign_ended') ORDER BY event_id DESC", (n, cid)):
        at = contract_log.seconds(event["created_at"])
        if event["kind"] == "campaign_ended":
            body = render("ship_end")
        else:
            body = json.loads(event["lines"])[0]["new"]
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
    role = authority(tx, row, user)
    active = results.active(tx, cid)
    players, hires = aboard(tx, row, viewer=user)
    row = upkeep.effective(tx, row)
    count = headcount(row, players, hires)
    lines = [escape(row["make"]), state(row), render("ship_stats", **values(row)), render("ship_summary", **values(row))]
    if content().ships:
        lines.append(effect_text(effect(row["mdmg"])))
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
    lines.append(render("ship_on" if row["transponder"] else "ship_offline"))
    for key in ("captain", "cargo", "notes"):
        if row[key]:
            lines.append(key.capitalize() + " · " + escape(row[key]))
    if wear := upkeep.manifest(tx, row, role):
        lines.extend([render("ship_repairs"), *wear])
    if not content().ships or not active or not role:
        footer = unavailable(tx, None, user, row)
    elif state(row):
        footer = render("ship_correct", ship=n) if role == "warden" and row["status"] == "active" else ""
    else:
        footer = render("ship_commands", ship=n) if role in ("warden", "crew") else ""
        if role == "warden":
            footer += render("ship_manage", ship=n)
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
        yield render("ship_wait" if linked else "ship_relink", roll=roll.shown, channel=roll.channel)
        yield from crew.status_lines(tx, roll, crew.effects(roll)[0], history=True)


def open_calls(tx, cid):
    offers, = tx.execute("SELECT count(*) FROM (SELECT DISTINCT o.test_id,o.slot FROM mosh_offers o "
                         "JOIN tests t USING(test_id) WHERE t.subject='ship' AND t.campaign_id=? "
                         "AND o.status='open')", (cid,)).fetchone()
    calls, = tx.execute("SELECT count(*) FROM question_records WHERE campaign_id=? AND kind='crew_check' "
                        "AND status='open'", (cid,)).fetchone()
    return render("ship_open_calls", offers=offers, calls=calls) if offers or calls else ""


def warning(tx, cid, leaving):
    if leaving is None:
        lines = [open_calls(tx, cid), *upkeep.ending(tx, cid)]
        if tx.execute("SELECT 1 FROM mosh_ships WHERE campaign_id=?", (cid,)).fetchone():
            lines.insert(0, render("ship_ending", campaign=cid))
        return "\n".join(filter(None, lines))
    elif seat := campaigns.seat_for(tx, cid, leaving):
        if (row := berth(tx, seat.character_id)) and row["campaign_id"] == cid:
            return render("ship_depart", ship=title(row)) + upkeep.affected(
                tx, row, passengers=[seat.character_id], closing=True)
    return ""

