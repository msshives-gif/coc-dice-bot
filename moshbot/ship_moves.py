"""Signed ship changes. Travel SBT 30–31, Hull and effects SBT 4, 35."""
from engine.table import pings
from engine.table.changes import valid_name
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot import attacks, campaigns, cards, combat_content, crew, rules, ships, wounds
from moshbot.content import content


TEXT = dict(name=70, captain=70, cargo=300, notes=500)
PAIRS = dict(hull="max_hull", fuel="max_fuel", battle_base="battle")
ITEMS = dict(weapons="hardpoints", upgrades="upgrade_slots")


def valid_text(key, value, limit):
    return cards.valid_text(value, limit) and (key != "name" or valid_name(value))


def preview(row, text, **terms):
    return Outcome("needs", need=Need(("ship",), ships.title(row) + "\n" + text,
                                      dict(revision=row["revision"], **terms)))


def update(call, field, value):
    if field not in ships.FIELDS and field not in ("transponder", "captain", "cargo", "notes"):
        raise ValueError(field)
    call.tx.execute(f"UPDATE mosh_ships SET {field}=? WHERE character_id=?", (value, call.character))


def set_fields(call, row, data):
    lines = []
    for k, limit in (*TEXT.items(), ("transponder", None)):
        v = data.get(k)
        if v is None or row[k] == v:
            continue
        if limit and not valid_text(k, v, limit):
            return refuse("ship_text")
        if k == "name":
            call.tx.execute("UPDATE characters SET name=? WHERE character_id=?", (v, call.character))
        else:
            update(call, k, v)
        if k == "transponder":
            lines.append(render("ship_on" if v else "ship_offline"))
        else:
            lines.append(render("roll_change", field=k, old=escape(row[k]) or "—", new=escape(v) or "—"))
    return "\n".join(lines) if lines else refuse("ship_same")


def adjust(call, row, data):
    field = data["field"].strip().casefold().replace(" ", "_")
    if field not in ships.FIELDS or not data["amount"]:
        return refuse("ship_field")
    new = row[field] + data["amount"]
    maximum = row[PAIRS[field]] if field in PAIRS else ships.FIELDS[field]
    floors = {limit: row[k] for k, limit in PAIRS.items()}
    floors.update({limit: len(ships.items(call.tx, call.character, k[:-1])) for k, limit in ITEMS.items()})
    if not floors.get(field, 0) <= new <= maximum:
        return refuse("ship_bounds", field=field, low=floors.get(field, 0), high=maximum, old=row[field])
    text = render("roll_change", field=field, old=row[field], new=new)
    if field == "mdmg":
        text += "\n" + render("ship_repair", effect=ships.effect(new)["name"])
    if not call.confirmed:
        return preview(row, text)
    update(call, field, new)
    return text


def retire(call, row, data):
    players, hires = ships.aboard(call.tx, row)
    names = ships.names(players | hires)
    if row["others"]:
        names = " · ".join(filter(None, (names, render("ship_other_people", n=row["others"]))))
    text = render("ship_release" if call.confirmed else "ship_release_preview",
                  reason=data["reason"], roster=names or "—")
    if not call.confirmed:
        return preview(row, text, aboard=list(players | hires), others=row["others"])
    call.tx.execute("DELETE FROM mosh_ship_crew WHERE ship_id=?", (call.character,))
    call.tx.execute("UPDATE mosh_ships SET status='retired',retired_reason=?,others=0 WHERE character_id=?",
                    (data["reason"], call.character))
    return text


def throw(call, pool):
    faces = call.dice(pool["dice"], pool["sides"])
    if pool["sides"] == 100:
        faces = [n % 100 for n in faces]
    return f'{ships.expression(pool)} · {rules.dice_text(faces)} = {sum(faces)}'


def fuel(call, row, data):
    move, amount = data["operation"], data["amount"]
    reason = data["reason"]
    if move == "jump":
        if amount is not None or reason:
            return refuse("ship_amount")
        if not row["jump"]:
            return refuse("ship_drive")
        if not row["cores"]:
            return refuse("ship_core")
        pool = content().ships["rules"]["jump"]
        text = render("ship_jump", old=row["cores"], new=row["cores"]-1,
                      days=throw(call, pool) if call.confirmed else ships.expression(pool))
        if not call.confirmed:
            return preview(row, text, pool=pool)
        update(call, "cores", row["cores"]-1)
        return text
    if not amount or move == "add" and reason:
        return refuse("ship_amount")
    leak = move == "spend" and ships.effect(row["mdmg"]).get("code") == "fuel_leak"
    new = row["fuel"] + (amount if move == "add" else -amount - int(leak))
    if new > row["max_fuel"]:
        return refuse("ship_overfill", old=row["fuel"], maximum=row["max_fuel"], new=new,
                      room=row["max_fuel"]-row["fuel"])
    if new < 0:
        return refuse("ship_balance" if row["max_fuel"] else "ship_empty_tank", ship=call.character,
                      old=row["fuel"], maximum=row["max_fuel"], new=new,
                      extra=render("ship_leak") if leak else "")
    text = render("ship_payment", move=move, amount=amount, old=row["fuel"], new=new,
                  reason=reason or "other") + (render("ship_leak") if leak else "")
    if move == "add":
        text += render("ship_cost")
    if not call.confirmed:
        return preview(row, text)
    update(call, "fuel", new)
    return text


def hull(row, amount):
    suit = dict(ap=row["hull"], dr=0, armour="Hull")
    net = wounds.protection(suit, amount, {}, False, None, [])
    total = row["mdmg"] + net
    text = render("ship_ignore" if suit["ap"] else "ship_break" if row["hull"] else "ship_through",
                  amount=amount, hull=row["hull"], net=net)
    return suit["ap"], total, text + "\n" + render("ship_total", old=row["mdmg"], new=total)


def reminder(item):
    """Keep the two exposures separate (SBT 4, 35 and PSG 32)."""
    text = ships.effect_text(item)
    if "smoke" in item:
        if content().combat:
            text += "\n" + render("ship_burn_route")
        text += "\n" + render("ship_smoke_route", hazard=item["smoke"])
    return text


def damage(call, row, data):
    amount, dice = data["amount"], (data["dice"] or "").lower().strip()
    plus, minus = data["advantage"], data["disadvantage"]
    if (bool(amount) == bool(dice) or amount and (plus or minus)
            or dice and not combat_content.DICE.fullmatch(dice)):
        return refuse("ship_hit")
    if not cards.valid_text(data["reason"] or "", 100):
        return refuse("ship_text")
    lines = [escape(data["reason"])] if data["reason"] else []
    edge = int(plus) - int(minus)
    if dice:
        mark = render("roll_cancelled") if plus and minus else {1: "[+]", -1: "[−]", 0: ""}[edge]
        if call.confirmed:
            hit = dict(damage=dice, edge=edge)
            attacks.damage(call, hit, {})
            amount = hit["amount"]
            lines.append(f'{dice} {mark} · {attacks.damage_dice(hit)} = {amount}')
        else:
            lines.append(render("ship_throw", dice=" ".join(filter(None, (dice, mark))), **ships.values(row)))
            count, sides, add = combat_content.DICE.fullmatch(dice).groups()
            ceiling = len(content().ships["megadamage"])-1
            low = int(add or 0) + (0 if sides == "100" else int(count))
            high = int(add or 0) + int(count) * (99 if sides == "100" else int(sides))
            start = row["mdmg"] + max(1, low-row["hull"])
            end = row["mdmg"] + max(0, high-row["hull"])
            if low <= row["hull"]:
                lines.append(render("ship_zero"))
            if end >= start:
                for i in range(min(start, ceiling), min(end, ceiling)+1):
                    item = ships.effect(i)
                    lines.append(f"{i} · {reminder(item)}")
    if amount is not None:
        left, total, note = hull(row, amount)
        lines.append(note)
        item = ships.effect(total)
        if total != row["mdmg"]:
            lines.append(reminder(item))
    players, hires = ships.aboard(call.tx, row)
    if not call.confirmed:
        return preview(row, "\n".join(lines), aboard=list(players | hires), tracker=content().ships["megadamage"])
    update(call, "hull", left)
    update(call, "mdmg", total)
    owners = []
    if total > row["mdmg"]:
        consequences(call, row, item, lines, players, hires, owners)
    notify = pings.recipients(call.actor, waiting=owners)
    if warning := crew.call_overflow(notify):
        lines.append(warning)
    ships.record(call, row, "damage", "\n".join(lines))
    return Outcome("done", notify=notify)


def consequences(call, row, item, lines, players, hires, owners):
    code = item.get("code")
    if "chance" in item:
        face = call.dice(1, 100)[0] % 100
        lost = face < item["chance"]
        key = ("ship_wipe" if lost else "ship_kept") if code == "navigation_offline" else "ship_chance"
        lines.append(render(key, face=face, chance=item["chance"], result=lost))
    if "dice" in item:
        pool = item["dice"]
        lines.append(throw(call, pool) + " " + pool["unit"])
    if code == "life_support":
        count = ships.headcount(row, players, hires)
        if content().care and row["crew_capacity"] and count <= 999999:
            lines.append(render("ship_air", capacity=row["crew_capacity"], people=count))
        else:
            lines.append(render("ship_air_manual"))
    if code == "hull_breach":
        save = content().ships["rules"]["breach_save"]
        for n in players:
            kind = content().ships["rules"].get("explosion", "fire")
            ready = content().combat and kind in content().combat["wounds"]
            note = render("ship_breach" if ready else "ship_breach_manual", sheet=n,
                          save=content().saves[save], kind=kind)
            event = call.journal.event("call", n, lines=(Line("call", None, note),))
            crew.ask(call, event, save, character=n, note=note)
            owner = campaigns.player(call.tx, call.campaign, n)
            owners.append(owner)
            lines.append(render("ship_breach_for", owner=owner, note=note))
        if not players:
            lines.append(render("ship_no_calls"))
        if hires or row["others"]:
            lines.append(render("ship_manual_body"))
