"""One open pairing per vessel. No turn or clock."""
from engine.table import contracts as c, pings, results, shown_ids
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Outcome, Post
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed as escape
from moshbot import economy, enemies, fittings, resupply, ship_moves, ships, upkeep


def current(tx, n):
    return tx.execute("SELECT * FROM mosh_engagements WHERE end_event IS NULL AND (ship_id=? OR enemy_id=?)",
                      (n, n)).fetchone()


def movement(tx, fight):
    if fight:
        return tx.execute("SELECT * FROM mosh_ship_movements WHERE open_event=? AND status IN ('sealed','revealed')",
                          (fight["open_event"],)).fetchone()


def summary(tx, fight):
    ship = ships.card(tx, fight["ship_id"])
    other = enemies.card(tx, fight["enemy_id"])
    return render("battle_pair", ship=escape(ship["name"]), enemy=enemies.identity(other), band=fight["band"])


def bands():
    return {r["name"]: r["evade"] for r in enemies.settings()["ranges"]}


def warning(ship, enemy):
    if abs(ship["class"] - enemy["class"]) > enemies.settings()["class_step"]:
        return render("battle_gap")
    return ""


def closed(tx, fight):
    ship = ships.card(tx, fight["ship_id"])
    enemy = enemies.card(tx, fight["enemy_id"])
    if why := ships.state(ship):
        return escape(ship["name"]) + " · " + why
    if why := enemies.state(enemy):
        return enemies.identity(enemy) + " · " + why


def pending_hit(tx, n):
    return tx.execute("SELECT g.*,h.test_id FROM mosh_engagements g JOIN mosh_ship_hits h USING(open_event) "
                      "WHERE ? IN (g.ship_id,g.enemy_id) AND h.status='pending' ORDER BY h.test_id LIMIT 1",
                      (n,)).fetchone()


def removal(tx, n):
    if hit := pending_hit(tx, n):
        active = results.active(tx, hit["campaign_id"])
        return Msg("battle_protected" if active else "battle_archived_hit", pair=summary(tx, hit),
                   campaign=hit["campaign_id"], roll=shown_ids.shown(tx, hit["test_id"]))
    fight = current(tx, n)
    if fight and results.active(tx, fight["campaign_id"]):
        return Msg("battle_end_first", ship=fight["ship_id"])


def blocked_motion(tx, fight, move):
    if closed(tx, fight):
        return Msg("battle_finish", ship=fight["ship_id"])
    if move and move["status"] == "revealed":
        for side, service, field in (("crew", ships, "ship_id"), ("enemy", enemies, "enemy_id")):
            if move[side + "_test"] is None:
                row = service.card(tx, fight[field])
                if ships.effect(row["mdmg"]).get("code") == "navigation_offline":
                    return Msg("battle_stranded", ship=fight["ship_id"])


def next_step(tx, fight, move, placement="need"):
    if reason := blocked_motion(tx, fight, move):
        return str(reason)
    if not move:
        return render("battle_await_seal")
    if move["status"] == "sealed":
        return render("battle_await_crew", ship=fight["ship_id"])
    if move["advantage"] == "choose":
        return render("battle_pick_first")
    return " · ".join(render("battle_" + ("need" if placement == "wait" and side == "crew" else placement)
                             + "_" + side, ship=fight["ship_id"])
                      for side in ("crew", "enemy") if move[side + "_test"] is None)


def instructions(tx, event):
    row = tx.execute("SELECT m.*,g.ship_id,g.enemy_id FROM mosh_ship_movements m "
                     "JOIN mosh_engagements g USING(open_event) WHERE controls_event=?", (event,)).fetchone()
    if not row:
        return ""
    if row["status"] != "revealed":
        return render("battle_void" if row["status"] == "void" else "battle_resolved")
    if row["advantage"] != "choose" and not (row["crew_test"] or row["enemy_test"] or blocked_motion(tx, row, row)):
        return render("battle_checks", ship=row["ship_id"])
    return next_step(tx, row, row, "post")


def ending(tx, cid):
    counts = [tx.execute("SELECT count(*) FROM mosh_engagements " + query, (cid,)).fetchone()[0] for query in (
        "WHERE campaign_id=? AND end_event IS NULL",
        "JOIN mosh_ship_movements USING(open_event) WHERE campaign_id=? AND status IN ('sealed','revealed')",
        "JOIN mosh_ship_hits USING(open_event) WHERE campaign_id=? AND status='pending'")]
    if any(counts):
        return render("battle_archive", pairs=counts[0], moves=counts[1], hits=counts[2])


def touches(tx, request):
    if request.action.kind == "ship":
        data = request.action.data["data"]
        if data.get("move") == "fuel" and data.get("operation") == "siphon" and data.get("source"):
            return (data["source"],)
    if request.action.kind == "ship" and request.action.data["data"].get("move") == "move":
        if fight := current(tx, request.action.character):
            return (fight["enemy_id"],)
    return ()


def void(tx, fight, event):
    tx.execute("UPDATE mosh_ship_movements SET status='void',outcome_event=? WHERE open_event=? AND status IN "
               "('sealed','revealed')", (event, fight["open_event"]))


def audience(call, row):
    return pings.recipients(call.actor, tx=call.tx, invited=ships.aboard(call.tx, row)[0])


def end_preview(call, row, fight, move, reminders):
    """Quote both targets and the exact movement, without showing a sealed order."""
    tx = call.tx
    from moshbot import ship_hits
    enemy = enemies.card(tx, fight["enemy_id"])
    lines = [render("battle_end_ask", pair=summary(tx, fight))]
    pending, earlier = [], []
    for side in ("ship", "enemy"):
        target = fight[side + "_id"]
        rows = tx.execute("SELECT open_event,test_id FROM mosh_ship_hits JOIN mosh_engagements USING(open_event) "
                          "WHERE campaign_id=? AND character_id=? AND status='pending' ORDER BY test_id",
                          (fight["campaign_id"], target)).fetchall()
        hits = [h for h in rows if h["open_event"] == fight["open_event"]]
        prior = [h["test_id"] for h in rows if h["open_event"] != fight["open_event"]]
        earlier.extend(prior)
        pending.extend(h["test_id"] for h in hits)
        rolls = ship_hits.numbers(tx, hits[:6]) + (" …" if len(hits) > 6 else "")
        card = render("battle_own_" + side, ship=target)
        lines.append(render("battle_end_hits", card=card, count=len(hits), rolls=rolls).rstrip())
        if prior:
            lines.append(render("battle_end_prior", card=card, count=len(prior)))
    if pending:
        lines.append(render("battle_end_review"))
    if earlier:
        lines.append(render("battle_prior_review"))
    motion = None
    if move:
        motion = [move[k] for k in ("seal_event", "controls_event", "crew_test", "enemy_test")]
        if move["status"] == "sealed":
            lines.append(render("battle_end_sealed"))
        else:
            checks = [render("battle_roll_" + side) for side in ("crew", "enemy") if not move[side + "_test"]]
            if move["advantage"] == "choose":
                checks.insert(0, render("battle_end_choice"))
            lines.append(render("battle_end_revealed", checks=", ".join(checks)))
    lines.extend(reminders)
    return ship_moves.preview(row, "\n".join(lines), open_event=fight["open_event"], range_event=fight["range_event"],
                              opponent_revision=enemy["revision"], motion=motion, pending=pending, earlier=earlier)


def engage(call, row, data):
    tx, n, cid = call.tx, call.character, call.campaign
    op, band, opponent = data["operation"], data["band"], data["enemy"]
    fight = current(tx, n)
    if op == "open":
        other = enemies.card(tx, opponent)
        if not other or other["campaign_id"] != cid or not enemies.authority(tx, cid, call.actor):
            return refuse("battle_pair_needed")
        if reason := enemies.state(other):
            return refuse("ship_inactive", state=reason)
        if fight or current(tx, opponent):
            return refuse("battle_busy")
    elif not fight:
        return refuse("battle_closed")
    elif opponent and opponent != fight["enemy_id"] or op == "end" and band:
        return refuse("battle_arguments")
    if op != "end" and band not in bands():
        return refuse("battle_band", bands=", ".join(bands()))
    lines, notify = [], ()
    if op == "open":
        lines = [render("battle_open", pair=summary(tx, dict(ship_id=n, enemy_id=opponent, band=band))),
                 warning(row, other), render("battle_next", ship=n)]
        notify = audience(call, row)
    else:
        move = movement(tx, fight)
        lines.append(summary(tx, dict(fight, band=band) if op == "range" else fight))
        if move:
            lines.append(render("battle_void"))
        lines.append(render("battle_range", band=band) if op == "range" else render("battle_end"))
    reminders = []
    if op == "end" and upkeep.due(tx, n) and not ships.state(row):
        reminders.append(render("ship_due" if upkeep.installed() else "ship_report_manual", ship=n))
    resupply.transition(call, row, fight, op, reminders)
    if op == "end" and not call.confirmed:
        return end_preview(call, row, fight, move, reminders)
    lines.extend(reminders)
    operation = "open_tracked" if op == "open" and economy.installed() else op
    event = ships.record(call, row, "engage", "\n".join(filter(None, lines)), operation=operation)
    if fight:
        void(tx, fight, event)
    if op == "open":
        tx.execute("INSERT INTO mosh_engagements(open_event,campaign_id,ship_id,enemy_id,band) VALUES(?,?,?,?,?)",
                   (event, cid, n, opponent, band))
    elif op == "range":
        set_band(tx, fight, band, event)
    else:
        tx.execute("UPDATE mosh_engagements SET end_event=? WHERE open_event=?", (event, fight["open_event"]))
    return Outcome("done", notify=notify)


def set_band(tx, fight, band, event):
    tx.execute("UPDATE mosh_engagements SET band=?,range_event=? WHERE open_event=?", (band, event, fight["open_event"]))


def validate(tx, row, data, fight):
    if not fight:
        return refuse("battle_closed")
    if why := closed(tx, fight):
        return refuse("ship_inactive", state=why)
    if fight["band"] not in bands():
        return refuse("battle_reset")
    choice, burn = data["course"], data["fuel"]
    if choice != "maintain" and ships.effect(row["mdmg"]).get("code") == "navigation_offline":
        return refuse("battle_navigation")
    minimum = bands()[fight["band"]]
    if choice == "evade" and burn < minimum:
        return refuse("battle_min", band=fight["band"], minimum=minimum)
    if choice == "maintain" and burn:
        return refuse("battle_coast")
    prior = movement(tx, fight)
    if prior and prior["status"] != "sealed":
        if why := blocked_motion(tx, fight, prior):
            return refuse(why.code, **why.params)
        return refuse("battle_movement")


def cost(row, burn):
    return burn + int(burn > 0 and ships.effect(row["mdmg"]).get("code") == "fuel_leak")


def seal(call, row, data):
    tx, n = call.tx, call.character
    fight = current(tx, n)
    if why := validate(tx, row, data, fight):
        return why
    choice, burn = data["course"], data["fuel"]
    spend = cost(row, burn)
    if spend > row["fuel"]:
        return refuse("battle_low", cost=spend, fuel=row["fuel"])
    old = movement(tx, fight)
    text = render("battle_seal", course=choice, fuel=burn, cost=spend, band=fight["band"])
    if old:
        text += "\n" + render("battle_replace")
    if not call.confirmed:
        return enemies.preview(call, row, text, open_event=fight["open_event"], prior=bool(old))
    if old and tx.execute("""
            SELECT 1 FROM question_records WHERE status='open' AND
              CASE WHEN json_valid(snapshot) THEN
                (kind='confirm' AND json_extract(snapshot,'$.terms.character')=?
                 AND json_extract(snapshot,'$.terms.change.data.move')='move')
                OR (kind='ship_reading' AND character_id=? AND json_extract(snapshot,'$.move')='move')
              END""", (fight["ship_id"], fight["ship_id"])).fetchone():
        text += "\n" + render("battle_late_seal")
    event = call.journal.event("enemy_seal", n, lines=(Line("enemy", None, text),))
    void(tx, fight, event)
    c.revise(tx, n)
    tx.execute("INSERT INTO mosh_ship_movements(seal_event,open_event,enemy_course,enemy_burn,status) "
               "VALUES(?,?,?,?,'sealed')", (event, fight["open_event"], choice, burn))
    notices = ()
    if not old:
        ship = ships.card(tx, fight["ship_id"])
        post = render("battle_notice", band=fight["band"], ship=fight["ship_id"])
        notices = (Post(post, call.campaign, (call.channel,), notify=audience(call, ship)),)
    return Outcome("done", announcements=notices)


def higher(a, b):
    return "crew" if a > b else "enemy" if b > a else "tie"


def sign(side):
    return render("bid_" + side)


def progress(fight, course):
    band = fight["band"]
    scale = list(bands())
    if course == "manual":
        return band, render("battle_manual", ship=fight["ship_id"])
    if not course:
        return band, render("battle_hold", band=band)
    index = scale.index(band) + (1 if course == "evade" else -1)
    if not 0 <= index < len(scale):
        return band, render("battle_escape" if course == "evade" else "battle_board", band=band)
    return scale[index], render("battle_progress", course=course, band=scale[index])


def declare(call, row, data):
    tx, n = call.tx, call.character
    fight = current(tx, n)
    if data.get("winner"):
        return choose(call, row, fight, data)
    if not fight:
        return refuse("battle_closed")
    sealed = movement(tx, fight)
    if not sealed:
        return refuse("battle_seal_first")
    if why := validate(tx, row, data, fight):
        return why
    course, burn = data["course"], data["fuel"]
    reading = data.get("reading")
    info = dict(amount=burn, operation="spend", reason="course", reading=reading)
    if burn:
        result = ship_moves.fuel(call, row, info)
        if isinstance(result, Outcome) and result.status != "needs":
            return result
    if not call.confirmed:
        payment = result.need.text if burn else ships.title(row)
        text = render("battle_declare", course=course, fuel=burn, band=fight["band"]) + "\n" + payment
        # The crew commits to its own spend and pairing. A replacement order is private.
        return ship_moves.preview(row, text, open_event=fight["open_event"])
    eid = fight["enemy_id"]
    other = enemies.card(tx, eid)
    ec, eb = sealed["enemy_course"], sealed["enemy_burn"]
    amount = cost(other, eb)
    if validate(tx, other, dict(course=ec, fuel=eb), fight) or amount > other["fuel"]:
        return refuse("battle_reseal")
    tx.execute("UPDATE mosh_enemy_ships SET fuel=fuel-? WHERE character_id=?", (amount, eid))
    c.revise(tx, eid)
    spent = row["fuel"] - ships.card(tx, n)["fuel"]
    advantage = higher(burn, eb)
    lines = [summary(tx, fight), render("battle_reveal", course=course, fuel=burn, enemy=ec, burn=eb)]
    lines.extend(fittings.notes(tx, n, "movement"))
    if burn:
        lines.append(result)
    roll = course != ec and "maintain" not in (course, ec)
    wish = None
    if roll:
        inclusive = higher(spent, amount)
        if inclusive != advantage:
            lines.append(render("battle_pick", bids=sign(advantage), costs=sign(inclusive)))
            advantage = "choose"
        else:
            lines.append(sign(advantage))
    else:
        wish = None if course == ec == "maintain" else "manual" if course == ec else ec if course == "maintain" else course
        band, outcome = progress(fight, wish)
        lines.extend((render("battle_skip"), outcome))
    c.revise(tx, n)
    event = call.journal.event("ship_move", n, lines=(Line("ship", None, "\n".join(lines)),
                               Line("fuel", other["fuel"], other["fuel"] - amount, character=eid)))
    tx.execute("UPDATE mosh_ship_movements SET course=?,burn=?,reveal_event=?,controls_event=?,advantage=?,inclusive=?,status=?,outcome_event=? "
               "WHERE seal_event=?", (course, burn, event, event if roll else None, advantage, higher(spent, amount), "revealed" if roll else "settled",
                                       None if roll else event, sealed["seal_event"]))
    if not roll:
        set_band(tx, fight, band, event)
    notify = pings.recipients(call.actor, tx=tx, request=call.campaign) if roll or wish == "manual" else ()
    return Outcome("done", notify=notify)


def choose(call, row, fight, data):
    move = movement(call.tx, fight)
    if not move or move["seal_event"] != data["seal_event"] or move["advantage"] != "choose":
        return refuse("battle_changed")
    if not enemies.authority(call.tx, call.campaign, call.actor):
        return refuse("refuse_gm")
    if why := blocked_motion(call.tx, fight, move):
        return refuse(why.code, **why.params)
    winner = move["inclusive"] if data["basis"] == "costs" else higher(move["burn"], move["enemy_burn"])
    text = "\n".join((render("battle_basis_" + data["basis"]), sign(winner)))
    event = ships.record(call, row, "move", text)
    call.tx.execute("UPDATE mosh_ship_movements SET advantage=?,controls_event=? WHERE seal_event=?",
                    (winner, event, move["seal_event"]))
    return Outcome("done")


def unarmed(tx, row):
    if ships.effect(row["mdmg"]).get("code") == "weapons_offline":
        return True
    if "armed" in row.keys():
        return not row["armed"]
    return row["source"] == "list" and not ships.items(tx, row["character_id"], "weapon")


def defensive(tx, row):
    if unarmed(tx, row):
        return False
    if "armed" in row.keys():
        return row["needs_weapon"]
    legacy = row["source"] == "list" and row["needs_weapon"]
    if not economy.installed():
        return legacy
    defensive_only = False
    for item in fittings.inventory(tx, row["character_id"]):
        if item["kind"] != "weapon":
            continue
        spec = fittings.matched(item)
        if spec is not None:
            if not spec.get("defensive"):
                return False
        elif item["changes"] is not None or not legacy:
            return False
        defensive_only = True
    return defensive_only


def check_block(tx, row, key, options, enemy):
    if key == "bankruptcy" and enemy:
        return Msg("enemy_only")
    n = row["character_id"]
    if key == "morale" and not enemy:
        return Msg("battle_morale_only")
    if options.get("secret") and not enemy:
        return Msg("battle_crew_secret")
    fight = current(tx, n) if enemies.settings() else None
    if (options.get("output_advantage") or options.get("output_disadvantage")) and (not fight or key != "battle"):
        return Msg("battle_output_only")
    pending = movement(tx, fight)
    moving = key == "thrusters" and pending and pending["status"] == "revealed"
    if options.get("seal_event") and (not moving or pending["seal_event"] != options["seal_event"]):
        return Msg("battle_changed")
    if fight and (key == "battle" or moving):
        if options.get("secret"):
            return Msg("battle_secret")
        if why := blocked_motion(tx, fight, pending if moving else None):
            return why
        scale = list(bands())
        if fight["band"] not in scale:
            return Msg("battle_reset")
        if moving:
            if pending["advantage"] == "choose":
                return Msg("battle_pick_first")
            if pending["enemy_test" if enemy else "crew_test"]:
                return Msg("battle_once")
        if key == "battle" and scale.index(fight["band"]) > scale.index(enemies.settings()["reach"]):
            return Msg("battle_far", band=fight["band"], reach=enemies.settings()["reach"])
    if key == "thrusters" and ships.effect(row["mdmg"]).get("code") == "navigation_offline":
        return Msg("battle_enemy_navigation" if enemy else "ship_navigation")
    if key == "battle" and not enemy and resupply.state(tx, n) == "empty":
        missing = row["source"] == "list" and not ships.items(tx, n, "weapon")
        route = resupply.correction(tx, n)
        if not missing:
            route = resupply.route(tx, row) + " " + route
        if economy.can_arm(tx, row):
            route += " " + fittings.arm_route(tx, row)
        return Msg("eco_failed", cause=render("eco_no_weapon" if missing else "eco_out"), route=route)
    if key == "battle" and unarmed(tx, row):
        if not enemy and economy.can_arm(tx, row):
            route = fittings.arm_route(tx, row)
            if resupply.state(tx, n) != "ready":
                route = resupply.route(tx, row) + " " + route
            return Msg("eco_unarmed", base=render("ship_battle_block"), route=route)
        return Msg("battle_unarmed" if enemy else "ship_battle_block")


def contest(tx, n, key):
    if enemies.settings() and key in ("thrusters", "battle"):
        fight = current(tx, n)
        if fight:
            pending = movement(tx, fight)
            if key == "battle" or pending and pending["status"] == "revealed":
                return fight, pending
    return None, None


def settle(call, test, fight, move, side, reading):
    tx = call.tx
    other = "enemy" if side == "crew" else "crew"
    prior = move[other + "_test"]
    tx.execute(f"UPDATE mosh_ship_movements SET {side}_test=? WHERE seal_event=?", (test, move["seal_event"]))
    if not prior:
        return
    previous = results.recorded_test(tx, prior).history[0].record

    def rank(saved):
        return (1 if saved["passed"] else -1) * (2 if saved["critical"] else 1)

    a, b = rank(reading), rank(previous)
    if a == b:
        wish = "manual" if reading["critical"] else None
    else:
        winner = side if a > b else other
        wish = move["course" if winner == "crew" else "enemy_course"]
    band, outcome = progress(fight, wish)
    reading["outcome"] = outcome
    event = call.journal.event("maneuver", call.character, lines=(Line("band", fight["band"], band),))
    tx.execute("UPDATE mosh_ship_movements SET status='settled',outcome_event=? WHERE seal_event=?",
               (event, move["seal_event"]))
    set_band(tx, fight, band, event)
