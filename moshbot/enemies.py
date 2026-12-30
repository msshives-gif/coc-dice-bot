"""Opponent cards. Only identity() can put a card on a public ship screen."""
import json

from engine.table import audience, contracts as c, pings
from engine.table.changes import valid_name
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape
from moshbot import campaigns, cards, contractors, ships
from moshbot.content import content
from moshbot.battle_content import OUTPUT

READ = "SELECT s.*,c.name,c.revision,c.owner FROM mosh_enemy_ships s JOIN characters c USING(character_id) "
FIELDS = ("class", *ships.STATS, "hull", "max_hull", "mdmg", "fuel", "max_fuel")
REASONS = ("destroyed", "fled", "surrendered", "other")
MOVES = ("check", "damage", "adjust", "retire", "move")


def settings():
    return (content().ships or {}).get("battle")


def authority(tx, cid, user, place="private"):
    return place == "private" and audience.is_gm(tx, cid, user)


def card(tx, n):
    return tx.execute(READ + "WHERE character_id=?", (n,)).fetchone()


def visible(tx, cid, user):
    if settings() and authority(tx, cid, user):
        return tx.execute(READ + "WHERE campaign_id=? ORDER BY character_id", (cid,)).fetchall()
    return []


def identity(row):
    return render("enemy_identity", name=escape(row["name"]), level=row["class"])


def title(row):
    return f'#{row["character_id"]} {identity(row)}'


def state(row):
    if row["status"] == "gone":
        return render("enemy_gone", reason=row["reason"])
    return ships.state(row)


def summary(row):
    return " · ".join(filter(None, (title(row), state(row))))


def profile(row):
    return render("enemy_profile", model=escape(row["model"]) or "—", output=row["output"],
                  weapons=render("enemy_defensive" if row["armed"] and row["needs_weapon"] else
                                 "enemy_armed" if row["armed"] else "enemy_unarmed"),
                  **{key: row[key] for key in FIELDS})


def page(tx, row, user, place):
    from moshbot import engagements
    n, cid = row["character_id"], row["campaign_id"]
    if not authority(tx, cid, user, place):
        return c.Page(render("refuse_gm"), (), (), "", ())
    lines = [profile(row), state(row), escape(row["notes"])]
    if content().ships:
        lines.append(ships.effect_text(ships.effect(row["mdmg"])))
    if fight := engagements.current(tx, n):
        lines.append(engagements.summary(tx, fight))
    history = []
    for entry in tx.execute("SELECT lines,created_at,m.status FROM events e LEFT JOIN mosh_ship_movements m "
                            "ON e.event_id=m.seal_event WHERE e.character_id=? "
                            "AND kind IN ('enemy','enemy_seal') ORDER BY event_id DESC", (n,)):
        body = json.loads(entry["lines"])[0]["new"].split("\n↳")[0]
        if entry["status"]:
            body += " · " + entry["status"]
        history.append(f'<t:{entry["created_at"]}:f> · {body}')
    for move in tx.execute("SELECT m.* FROM mosh_ship_movements m JOIN mosh_engagements USING(open_event) "
                           "WHERE enemy_id=? ORDER BY seal_event DESC LIMIT 1", (n,)):
        lines.append(render("enemy_last", course=move["enemy_course"], fuel=move["enemy_burn"], status=move["status"]))
    section = contractors.section("history", render("ship_history"), history)
    blocker = engagements.removal(tx, n)
    footer = str(blocker) if blocker and blocker.code == "battle_archived_hit" else ""
    return c.Page(title(row), (), tuple(filter(None, lines)), footer, (), (section,))


def receipts(tx, events, viewer, place):
    for key in events:
        event = tx.execute("SELECT * FROM events WHERE event_id=? AND kind IN ('enemy','enemy_seal')",
                           (key,)).fetchone()
        if event:
            line = json.loads(event["lines"])[0]
            if place == "channel":
                return (line["old"],) if line["old"] else ()
            row = card(tx, event["character_id"])
            if row and authority(tx, row["campaign_id"], viewer.user, place):
                return (title(row), line["new"])
            return (render("refuse_gm"),)


def scope(tx, request):
    a, cid = request.action, request.campaign
    row = card(tx, a.character)
    if not settings():
        campaigns.deny("battle_off")
    if (not row or not cid or row["campaign_id"] != cid or not authority(tx, cid, request.actor)
            or request.in_place or a.test or a.contest or ships.membership(tx, request.channel, request.actor) != cid):
        campaigns.deny("refuse_gm")
    check = a.kind == "start_test"
    data = a.data["options" if check else "data"]
    move = "check" if check else data["move"]
    if move not in MOVES:
        campaigns.deny("enemy_only")
    if move == "damage" and data.get("hit_test"):
        from moshbot import ship_hits
        if why := ship_hits.check_request(tx, data):
            campaigns.deny(why)
    correcting = move == "damage" and data.get("hit_test") and data.get("reading") == "void"
    if not correcting and (row["status"] == "gone" or state(row) and move not in ("adjust", "retire")):
        campaigns.deny("ship_inactive", state=state(row))
    if check:
        subject = a.data["subject"]
        if not isinstance(subject, dict) or subject.get("kind") != "enemy":
            campaigns.deny("enemy_only")
        if data.get("purpose") or data.get("skill") or data.get("helper") or data.get("helper_effects") is not None:
            campaigns.deny("enemy_helper")
        from moshbot import engagements
        if why := engagements.check_block(tx, row, subject["key"], data, True):
            campaigns.deny(why.code, **why.params)
        return c.EventScope("anyone", (), (c.EventPermit("maneuver", a.character),), may=audience.GM,
                            versions=(c.TestPermit(),), record_campaign=True)
    kind = "enemy_seal" if move == "move" else "enemy"
    return c.EventScope("anyone", (c.EventPermit(kind, a.character),), may=audience.GM, record_campaign=True)


def new(call, data):
    if not settings():
        return refuse("battle_off")
    cid, name = data["campaign"], data["name"]
    if not authority(call.tx, cid, call.actor) or ships.membership(call.tx, call.channel, call.actor) != cid:
        return refuse("refuse_gm")
    if not valid_name(name) or not cards.valid_text(name, 70) or not cards.valid_text(data["notes"], 300):
        return refuse("enemy_text")
    model = data.get("model")
    if model:
        p = next((p for p in content().ships["list"] if model.casefold() == p["name"].casefold()), None)
        if not p or any(data[k] is not None for k in (*ships.STATS, "class", "output", "armed", "hull")):
            return refuse("enemy_model")
        row = {k: p[k] for k in (*ships.STATS, "class", "hull")}
        row.update(model=p["name"], armed=bool(p["weapons"]), needs_weapon=p["needs_weapon"],
                   output=ships.expression(p["output"]), max_fuel=p["fuel"])
    else:
        if any(data[k] is None for k in ships.STATS):
            return refuse("ship_custom")
        expr = (data["output"] if data["output"] is not None else "0").strip().lower()
        if not OUTPUT.fullmatch(expr):
            return refuse("enemy_output")
        row = {k: data[k] or 0 for k in (*ships.STATS, "class", "hull")}
        armed = bool(expr.lstrip("0")) if data["armed"] is None else data["armed"]
        row.update(model="", armed=armed, needs_weapon=False, output=expr, max_fuel=data["fuel"] or 0)
    row.update(fuel=row["max_fuel"] if data["fuel"] is None else data["fuel"], max_hull=row["hull"],
               mdmg=0, notes=data["notes"], campaign_id=cid)
    for key in (*ships.STATS, "class", "hull", "fuel"):
        cap = row["max_fuel"] if key == "fuel" else ships.FIELDS[key]
        if not 0 <= row[key] <= cap:
            return refuse("ship_range", field=key, maximum=cap)
    if not call.confirmed:
        text = "\n".join((escape(name), profile(row), escape(row["notes"])))
        return Outcome("needs", need=Need(("enemy_new",), text, row))
    return c.start_sheet(call, name, "enemy", limit=100)


def start(call, name):
    if not call.confirmed or call.action.kind != "enemy_new":
        return refuse("refuse_gm")
    row = call.confirmed.need.shown
    # The primary Warden holds campaign opponents. An assistant can return as a player,
    # and the generic owner list always includes its owner's made records.
    keeper = pings.primary_gm(call.tx, row["campaign_id"])
    if not keeper or keeper != call.actor and c.full(call.tx, keeper, variant="enemy", limit=100):
        return refuse("enemy_holder")
    if keeper != call.actor:
        call.tx.execute("UPDATE characters SET owner=? WHERE character_id=?", (keeper, call.character))
    call.tx.execute("INSERT INTO mosh_enemy_ships(character_id,campaign_id,model,class,thrusters,battle,systems,"
                    "hull,max_hull,output,armed,needs_weapon,fuel,max_fuel,notes) VALUES(:id,:campaign_id,:model,:class,"
                    ":thrusters,:battle,:systems,:hull,:max_hull,:output,:armed,:needs_weapon,:fuel,:max_fuel,:notes)",
                    dict(row, id=call.character))
    return record(call, profile(row) + "\n" + escape(row["notes"]))


def movement_terms(ship):
    code = ships.effect(ship["mdmg"]).get("code")
    return ship["fuel"], ship["max_fuel"], code if code in ("navigation_offline", "fuel_leak", "destroyed") else None


def record(call, text, *, public=None, before=None):
    from moshbot import engagements
    fight = engagements.current(call.tx, call.character) if before else None
    sealed = engagements.movement(call.tx, fight)
    cancel = (sealed and sealed["status"] == "sealed"
              and movement_terms(before) != movement_terms(card(call.tx, call.character)))
    if cancel:
        text += "\n" + render("battle_invalidated" if not engagements.closed(call.tx, fight) else "battle_finish",
                               ship=fight["ship_id"])
    elif sealed and sealed["status"] == "revealed":
        if why := engagements.blocked_motion(call.tx, fight, sealed):
            text += "\n" + str(why)
    c.revise(call.tx, call.character)
    event = call.journal.event("enemy", call.character, lines=(Line("enemy", public, text),))
    if cancel:
        engagements.void(call.tx, fight, event)
    return Outcome("done", redraw=("receipt",))


def preview(call, row, text, **terms):
    return Outcome("needs", need=Need(("enemy",), title(row) + "\n" + text, dict(revision=row["revision"], **terms)))


def change(call, data):
    from moshbot import engagements, ship_hits, ship_moves
    row = card(call.tx, call.character)
    move = data["move"]
    if move == "move":
        return engagements.seal(call, row, data)
    if move == "damage":
        if "hit_test" in data:
            return ship_hits.apply(call, row, data)
        return ship_hits.damage(call, row, data)
    if move == "retire":
        if data["reason"] not in REASONS:
            return refuse("enemy_reason")
        if why := engagements.removal(call.tx, call.character):
            return refuse(why.code, **why.params)
        text = render("enemy_gone", reason=data["reason"])
        if not call.confirmed:
            return preview(call, row, text)
        call.tx.execute("UPDATE mosh_enemy_ships SET status='gone',reason=? WHERE character_id=?",
                        (data["reason"], call.character))
        return record(call, text)
    field = data["field"].strip().casefold().replace(" ", "_")
    if field not in FIELDS or not data["amount"]:
        return refuse("enemy_field", fields=", ".join(k.replace("_", " ") for k in FIELDS))
    low = next((row[k] for k, v in ship_moves.PAIRS.items() if v == field and k in FIELDS), 0)
    high = row[ship_moves.PAIRS[field]] if field in ship_moves.PAIRS else ships.FIELDS[field]
    new = row[field] + data["amount"]
    if not low <= new <= high:
        return refuse("ship_bounds", field=ships.field_name(field), low=low, high=high, old=row[field])
    text = render("roll_change", field=ships.field_name(field), old=row[field], new=new)
    if field == "mdmg":
        text += "\n" + ships.effect_text(ships.effect(new))
    if not call.confirmed:
        return preview(call, row, text)
    call.tx.execute(f"UPDATE mosh_enemy_ships SET {field}=? WHERE character_id=?", (new, call.character))
    return record(call, text, before=row)
