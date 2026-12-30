"""Battle output, outstanding impacts and private choices at Hull. SBT 35, 37."""
from engine.table import audience, results, shown_ids
from engine.table.outcomes import refuse
from engine.table.records import Outcome
from engine.text.i18n import render
from moshbot import attacks, enemies, engagements, fittings, ship_moves, ships, upkeep
from moshbot.content import content


def marks(plus, minus):
    return " ".join(filter(None, ("[+]" if plus else "", "[−]" if minus else "")))


def attack(call, test, fight, row, target, reading, superior, options):
    data, tx = enemies.settings(), call.tx
    enemy = reading["kind"] == "enemy"
    crew, card = (target, row) if enemy else (row, target)
    lines = reading["battle"] = [render("battle_show", pair=engagements.summary(tx, fight))]
    if note := engagements.warning(crew, card):
        lines.append(note)
    if superior:
        lines.append(render("battle_class"))
    if not enemy:
        lines.extend(fittings.notes(tx, call.character, "battle"))
        weapons = ships.items(tx, call.character, "weapon")
        if weapons:
            equipment = render("battle_weapons", weapons=", ".join(weapons))
            lines.append(equipment if len(equipment) <= 550 else render("battle_inventory", ship=call.character))
    # SBT 23, 29. Defensive equipment still allows a check.
    source = row if reading["passed"] else target
    empty = bool(reading.get("supply_choice"))
    if empty and not reading["passed"]:
        if engagements.defensive(tx, row):
            lines.append(render("eco_defense_safe"))
        else:
            reading["mutual"] = True
            lines.append(render("eco_mutual"))
    defensive = engagements.defensive(tx, source)
    if defensive:
        reading["defensive"] = True
        lines.append(render("battle_defended" if reading["passed"] else "battle_no_failure"))
        if reading["passed"] and empty:
            lines.append(render("eco_defense_safe"))
    if empty or enemy and reading.get("automatic_hit"):
        lines.append(render("battle_auto_stress"))
    if defensive:
        return ()
    critical = reading["critical"]
    automatic = data["failure"] if reading.get("automatic_hit") or empty and reading["passed"] else 0
    if reading["passed"]:
        kind, n = "dealt", target["character_id"]
        plus = options.get("output_advantage", False)
        minus = options.get("output_disadvantage", False)
        if plus or minus:
            lines.append(render("battle_output_input", signs=marks(plus, minus)))
        plus = plus or superior
        if not enemy and upkeep.effects(row, "all_rolls_sign"):
            lines.append(render("battle_issue_sign"))
            minus = True
        hit = dict(damage=row["output"], edge=int(plus) - int(minus))
        attacks.damage(call, hit, {})
        multiple = data["critical"] if critical else 1
        amount = hit["amount"] * multiple
        if not enemy and row["source"] == "custom" and not amount:
            lines.append(render("battle_custom"))
        else:
            mark = ship_moves.damage_mark(plus, minus)
            lines.append(render("battle_output", dice=attacks.damage_dice(hit) or str(hit["amount"]),
                                sign=mark + (" " if mark else ""), multiple=f" × {multiple}" if critical else "",
                                amount=amount))
        if not amount and not automatic:
            if row["output"] != "0" or enemy or row["source"] != "custom":
                lines.append(render("battle_none"))
            return ()
    else:
        kind, n = "own", call.character
        amount = data["fumble" if critical else "failure"]
        lines.append(render("battle_failure", amount=amount))
    tx.execute("INSERT INTO mosh_ship_hits(test_id,open_event,character_id,kind,amount,automatic) VALUES(?,?,?,?,?,?)",
               (test, fight["open_event"], n, kind, amount, automatic))
    if not enemies.authority(tx, call.campaign, call.actor):
        return tuple(user for user, role in tx.execute("SELECT user_id,role FROM campaign_people "
                     "WHERE campaign_id=? AND status='active'", (call.campaign,)) if role in audience.gm_roles())
    return ()


def lookup(tx, test):
    return tx.execute("SELECT h.*,e.end_event,e.campaign_id,e.enemy_id FROM mosh_ship_hits h "
                      "JOIN mosh_engagements e USING(open_event) WHERE test_id=?", (test,)).fetchone()


def lines(tx, test, saved):
    parts = list(saved.get("battle", ()))
    if saved.get("outcome"):
        fight = engagements.current(tx, test.character)
        active = fight and enemies.settings() and results.active(tx, test.campaign) and tx.execute(
            "SELECT 1 FROM mosh_ship_movements WHERE open_event=? AND outcome_event=? AND ? IN (crew_test,enemy_test)",
            (fight["open_event"], fight["range_event"], test.id)).fetchone()
        parts.append(saved["outcome"] if active else saved["outcome"].split(" Warden")[0])
    if parts:
        hit = lookup(tx, test.id)
        if hit:
            if hit["status"] == "applied":
                parts.append(render("eco_ignored" if hit["reading"] == "shield" else "battle_applied"))
            elif hit["status"] == "void":
                parts.append(render("battle_void_hit"))
            elif not results.active(tx, test.campaign):
                parts.append(render("ship_end"))
            elif hit["end_event"]:
                parts.append(render("battle_ended_hit"))
            else:
                parts.append(render("battle_use"))
    return parts


def partners(tx, hit):
    if hit["automatic"]:
        return {}
    rows = tx.execute("SELECT * FROM mosh_ship_hits WHERE open_event=? AND character_id=? AND kind!=? "
                      "AND automatic=0 AND status='pending' ORDER BY test_id",
                      (hit["open_event"], hit["character_id"], hit["kind"]))
    return {row["test_id"]: row for row in rows}


def numbers(tx, group):
    return ", ".join("#" + str(shown_ids.shown(tx, h["test_id"])) for h in group)


def own_hits(tx, hit):
    """Bound the list of roll numbers in one correction and the resulting post edits."""
    return tx.execute("SELECT * FROM mosh_ship_hits WHERE open_event=? AND character_id=? "
                      "AND kind='own' AND automatic=0 AND status='pending' ORDER BY test_id LIMIT 40",
                      (hit["open_event"], hit["character_id"])).fetchall()


def refused(tx, hit, end):
    if not hit:
        return "battle_invalid"
    if not results.active(tx, hit["campaign_id"]):
        return "camp_closed"
    if hit["status"] != "pending":
        if hit["reading"] == "shield":
            return "eco_ignored"
        return "battle_again" if hit["status"] == "applied" else "battle_void_hit"
    if bool(hit["end_event"]) != end:
        return "battle_ended_hit" if hit["end_event"] else "battle_invalid"


def check_request(tx, data):
    """A settled hit takes precedence over later changes to its target."""
    if key := data.get("hit_test"):
        return refused(tx, lookup(tx, key), data["end"])


def options(tx, group, row):
    hit = group[0]
    dealt = sum(h["amount"] for h in group if h["kind"] == "dealt")
    auto = hit["automatic"]
    own = auto or sum(h["amount"] for h in group if h["kind"] == "own")
    enemy = hit["character_id"] == hit["enemy_id"]
    ship = row if enemy else upkeep.effective(tx, row)
    extra = 0 if enemy else sum(e["amount"] for _, e in upkeep.effects(ship, "fragile"))
    choices = {}
    for policy in (("ignore", "combine", "bypass") if auto else ("combine", "bypass") if own else ("plain",)):
        incoming = dealt + (own if policy == "combine" else 0)
        bypass = own if policy == "bypass" else 0
        for fragile in (("before", "after") if extra else ("",)):
            label = render("battle_" + policy)
            if fragile:
                label += " · " + render("ship_choice_" + fragile)
            left, total, _ = ship_moves.hull(ship, incoming, extra, fragile, bypass=bypass)
            note = render("battle_reading", label=label, hull=left, total=total)
            choices[policy + fragile] = dict(amount=incoming, bypass=bypass, reading=fragile,
                                              note=note, label=label)
    if not enemy and len(group) == 1 and (item := fittings.special(tx, hit["character_id"], "ignore_hit")):
        label = render("ship_choice_shield")
        choices["shield"] = dict(amount=0, reading="shield", note=render("eco_shield", item=item["name"]), label=label)
    return choices


def damage(call, row, data):
    amount, dice = data["amount"], (data.get("dice") or "").strip().lower()
    if not data.get("hit_test"):
        if why := ship_moves.invalid_hit(data, dice):
            return refuse(why)
    lines = [data["note"]] if data.get("note") else []
    if data.get("reason"):
        from engine.text.post_text import escape_typed
        lines.append(escape_typed(data["reason"]))
    if dice:
        if not call.confirmed:
            lines.extend(ship_moves.dice_preview(row, dice, data["advantage"], data["disadvantage"], enemy=True))
            return enemies.preview(call, row, "\n".join(lines), tracker=content().ships["megadamage"])
        hit = dict(damage=dice, edge=int(data["advantage"]) - int(data["disadvantage"]))
        attacks.damage(call, hit, {})
        amount = hit["amount"]
        lines.append(f'{dice} · {attacks.damage_dice(hit)} = {amount}')
    left, total, text = ship_moves.hull(row, amount, bypass=data.get("bypass", 0))
    if total > ships.FIELDS["mdmg"]:
        return refuse("ship_range", field="mdmg", maximum=ships.FIELDS["mdmg"])
    lines.append(text)
    item = ships.effect(total)
    if total > row["mdmg"]:
        lines.append(ships.effect_text(item, preview=not call.confirmed))
    if not call.confirmed:
        return enemies.preview(call, row, "\n".join(lines), tracker=item)
    if total > row["mdmg"]:
        ship_moves.effect_dice(call, item, lines)
        lines.append(render("battle_private_damage"))
        if item.get("code") != "destroyed":
            lines.append(render("battle_route", ship=call.character))
    call.tx.execute("UPDATE mosh_enemy_ships SET hull=?,mdmg=? WHERE character_id=?", (left, total, call.character))
    return enemies.record(call, "\n".join(lines), before=row, public=data.get("announcement"))


def apply(call, row, data):
    tx, n = call.tx, call.character
    hit = lookup(tx, data["hit_test"])
    if why := refused(tx, hit, data["end"]):
        return refuse(why)
    if hit["character_id"] != n or hit["campaign_id"] != call.campaign:
        return refuse("battle_invalid")
    if row["revision"] != data.get("quoted"):
        return refuse("battle_stale")
    enemy = n == hit["enemy_id"]
    policy = data.get("reading")
    if policy == "void":
        group = [hit]
        if data.get("void_own"):
            group = own_hits(tx, hit)
            if len(group) < 2 or group[0]["test_id"] != hit["test_id"]:
                return refuse("battle_reload")
            text = render("battle_correct_own", rolls=numbers(tx, group), count=len(group),
                          amount=sum(h["amount"] for h in group))
        elif hit["kind"] == "own":
            text = render("battle_correct_single", roll=numbers(tx, group), amount=hit["amount"])
        else:
            text = numbers(tx, group) + " · " + render("battle_correct")
        if not call.confirmed:
            return enemies.preview(call, row, text) if enemy else ship_moves.preview(row, text)
        rolls = numbers(tx, group)
        receipt = rolls + " · " + render("battle_adjusted_many" if len(group) > 1 else "battle_adjusted")
        if enemy:
            public = rolls + " · " + render("battle_void_hits" if len(group) > 1 else "battle_void_hit")
            result = enemies.record(call, receipt, public=public)
        else:
            ships.record(call, row, "damage", receipt, operation="void")
            result = Outcome("done")
    else:
        group = [hit]
        if partner := data.get("partner"):
            other = partners(tx, hit).get(partner)
            if not other:
                return refuse("battle_stale")
            group.append(other)
        selected = options(tx, group, row).get(policy)
        if not selected:
            return refuse("battle_invalid")
        rolls = numbers(tx, group)
        fields = dict(data, **selected, dice=None, advantage=False, disadvantage=False, reason=None)
        fields["note"] = rolls + " · " + selected["note"]
        if not enemy:
            players, hires = ships.aboard(tx, row)
            if players or hires:
                fields["note"] += "\n" + render("eco_aboard", roster=ships.names(players | hires))
        fields["announcement"] = rolls + " · " + render("battle_applied")
        result = (damage if enemy else ship_moves.damage)(call, row, fields)
        if result.status != "done":
            return result
    event = tx.execute("SELECT event_id FROM events WHERE request=? AND character_id=? AND kind IN "
                       "('ship_damage','enemy')", (call.request, n)).fetchone()[0]
    for h in group:
        tx.execute("UPDATE mosh_ship_hits SET status=?,applied_event=?,reading=? WHERE test_id=?",
                   ("void" if policy == "void" else "applied", event, policy, h["test_id"]))
    return result
