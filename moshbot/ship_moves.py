"""Signed ship changes. Travel SBT 30–31, Hull and effects SBT 4, 35."""
from engine.table import pings
from engine.table.changes import valid_name
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot import attacks, campaigns, cards, combat_content, crew, rules, ships, upkeep, wounds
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
    if field not in ships.FIELDS and field not in ("transponder", "captain", "cargo", "notes", "output"):
        raise ValueError(field)
    call.tx.execute(f"UPDATE mosh_ships SET {field}=? WHERE character_id=?", (value, call.character))


def set_fields(call, row, data):
    from moshbot import economy
    with_terms = any(data.get(k) is not None for k in ("employer", "output"))
    lines = []
    for k, limit in (*TEXT.items(), ("transponder", None)):
        v = data.get(k)
        if v is None or row[k] == v:
            continue
        if limit and not valid_text(k, v, limit):
            return refuse("ship_text")
        if call.confirmed or not with_terms:
            if k == "name":
                call.tx.execute("UPDATE characters SET name=? WHERE character_id=?", (v, call.character))
            else:
                update(call, k, v)
        if k == "transponder":
            lines.append(render("ship_on" if v else "ship_offline"))
        else:
            lines.append(render("roll_change", field=k, old=escape(row[k]) or "—", new=escape(v) or "—"))
    if with_terms:
        return economy.set_fields(call, row, data, lines)
    return "\n".join(lines) if lines else refuse("ship_same")


def adjust(call, row, data):
    field = data["field"].strip().casefold().replace(" ", "_")
    from moshbot import economy
    if field in economy.LIMITS and data["amount"]:
        return economy.adjust(call, row, field, data["amount"])
    if field not in ships.FIELDS or not data["amount"]:
        return refuse("ship_field")
    new = row[field] + data["amount"]
    maximum = row[PAIRS[field]] if field in PAIRS else ships.FIELDS[field]
    floors = {limit: row[k] for k, limit in PAIRS.items()}
    floors.update({limit: len(ships.items(call.tx, call.character, k[:-1])) for k, limit in ITEMS.items()})
    if not floors.get(field, 0) <= new <= maximum:
        return refuse("ship_bounds", field=ships.field_name(field), low=floors.get(field, 0), high=maximum, old=row[field])
    text = render("roll_change", field=ships.field_name(field), old=row[field], new=new)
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
    if players:
        text += upkeep.affected(call.tx, row, passengers=players, closing=True)
    if not call.confirmed:
        from moshbot import bankruptcy, economy
        awards = bankruptcy.outstanding(call.tx, call.campaign, call.character)
        prompts = economy.pending(call.tx, call.character)
        if awards or prompts:
            text += "\n" + render("eco_forfeit", awards=awards, prompts=prompts)
        return preview(row, text, aboard=list(players | hires), others=row["others"],
                       **(dict(awards=awards, prompts=prompts) if awards or prompts else {}))
    call.tx.execute("DELETE FROM mosh_ship_crew WHERE ship_id=?", (call.character,))
    call.tx.execute("UPDATE mosh_ships SET status='retired',retired_reason=?,others=0 WHERE character_id=?",
                    (data["reason"], call.character))
    return text


def throw(call, pool):
    faces = call.dice(pool["dice"], pool["sides"])
    if pool["sides"] == 100:
        faces = [n % 100 for n in faces]
    return f'{ships.expression(pool)} · {rules.dice_text(faces)} = {sum(faces)}'


def bounds(dice):
    count, sides, add = combat_content.DICE.fullmatch(dice).groups()
    low = int(add or 0) + (0 if sides == "100" else int(count))
    high = int(add or 0) + int(count) * min(99, int(sides))
    return low, high


def invalid_hit(data, dice):
    amount = data["amount"]
    if (bool(amount) == bool(dice) or amount and (data["advantage"] or data["disadvantage"])
            or dice and not combat_content.DICE.fullmatch(dice)):
        return "ship_hit"
    if not cards.valid_text(data["reason"] or "", 100):
        return "ship_text"


def readings(row, move, data):
    if move == "fuel":
        leaks = len(upkeep.effects(row, "fuel_leak"))
        if (not leaks or data["operation"] != "spend" or not data["amount"] or
                ships.effect(row["mdmg"]).get("code") != "fuel_leak"):
            return
        cost = data["amount"] + leaks
        return [(key, render("ship_spend", amount=value, old=row["fuel"], new=row["fuel"]-value),
                 value > row["fuel"]) for key, value in (("once", cost), ("both", cost+1))]
    extra = sum(e["amount"] for _, e in upkeep.effects(row, "fragile"))
    if not extra:
        return
    amount, dice = data["amount"], (data["dice"] or "").strip().lower()
    if invalid_hit(data, dice):
        return
    if dice:
        low, high = bounds(dice)
    else:
        low = high = amount
    return [(key, render("ship_fragile_range", extra=extra, low=hull(row, low, extra, key)[2],
                         high=hull(row, high, extra, key)[2]) if dice else hull(row, amount, extra, key)[2],
             False) for key in ("before", "after")]


def jump(call, row):
    pool = content().ships["rules"]["jump"]
    chances = upkeep.effects(row, "core_failure") + upkeep.effects(row, "jump_delay")
    from moshbot import fittings
    lines = [*upkeep.travel_notes(row), *fittings.notes(call.tx, call.character, "travel")]
    if upkeep.other_dice(row):
        lines.append(render("ship_other_dice"))
    if not call.confirmed:
        lines.extend(f"#{n} · " + upkeep.defect(e) for n, e in chances)
        lines.append(render("ship_jump", old=row["cores"], new=row["cores"]-1, days=ships.expression(pool)))
        return preview(row, "\n".join(lines), pool=pool)
    delays = []
    for n, change in chances:
        face = call.dice(1, 100)[0] % 100
        hit = face < change["chance"]
        label = render("ship_chance_" + change["code"])
        result = render("ship_trigger" if hit else "ship_miss")
        lines.append(f"#{n} · {label} · " + render("ship_chance", face=face, chance=change["chance"], result=result))
        if hit and change["code"] == "core_failure":
            lines.append(render("ship_failed_core", ship=call.character))
            return "\n".join(lines)
        if hit:
            delays.append(throw(call, change) + " " + change["unit"])
    if delays:
        lines.append(render("ship_delayed", old=row["cores"], new=row["cores"]-1, duration=" · ".join(delays)))
        if len(delays) > 1:
            lines.append(render("ship_many_delays"))
    else:
        lines.append(render("ship_jump", old=row["cores"], new=row["cores"]-1, days=throw(call, pool)))
    update(call, "cores", row["cores"]-1)
    return "\n".join(lines)


def fuel(call, row, data):
    from moshbot import economy, fittings
    if data["operation"] in ("siphon", "cores"):
        return economy.supply(call, row, data)
    row = upkeep.effective(call.tx, row)
    move, amount = data["operation"], data["amount"]
    reason = data["reason"]
    if move == "jump":
        if amount is not None or reason:
            return refuse("ship_amount")
        if not row["jump"]:
            return refuse("ship_drive")
        if not row["cores"]:
            return refuse("ship_core")
        return jump(call, row)
    if not amount or move == "add" and reason:
        return refuse("ship_amount")
    leak = move == "spend" and ships.effect(row["mdmg"]).get("code") == "fuel_leak"
    leaks = len(upkeep.effects(row, "fuel_leak")) if move == "spend" else 0
    reading = data.get("reading")
    if leaks and leak and reading not in ("both", "once"):
        return refuse("ship_reselect")
    extra = leaks + int(leak and reading != "once")
    note = render("ship_leak") if leak else ""
    if leaks:
        note = render("ship_surcharge", extra=extra)
        if leak:
            note += " " + render("ship_choice_" + reading)
    new = row["fuel"] + (amount if move == "add" else -amount - extra)
    if new > row["max_fuel"]:
        return refuse("ship_overfill", old=row["fuel"], maximum=row["max_fuel"], new=new,
                      room=row["max_fuel"]-row["fuel"])
    if new < 0:
        return refuse("ship_balance" if row["max_fuel"] else "ship_empty_tank", ship=call.character,
                      old=row["fuel"], maximum=row["max_fuel"], new=new,
                      extra=note)
    text = render("ship_payment", move=move, amount=amount, old=row["fuel"], new=new,
                  reason=reason or "other") + note
    if reason == "travel":
        text = "\n".join([text, *upkeep.travel_notes(row), *fittings.notes(call.tx, call.character, "travel")])
    if move == "add":
        text += economy.quote(call, row, amount)
    if not call.confirmed:
        return preview(row, text)
    update(call, "fuel", new)
    return text


def hull(row, amount, extra=0, reading=None, *, bypass=0):
    if reading == "before":
        amount += extra
    suit = dict(ap=row["hull"], dr=0, armour="Hull")
    net = wounds.protection(suit, amount, {}, False, None, [])
    total = row["mdmg"] + net + (extra if reading == "after" else 0)
    text = render("ship_ignore" if suit["ap"] else "ship_break" if row["hull"] else "ship_through",
                  amount=amount, hull=row["hull"], net=net)
    if reading == "after":
        text = render("ship_after_hull", amount=amount, hull=row["hull"], left=suit["ap"], absorbed=amount-net,
                      net=net, extra=extra, taken=net+extra)
    elif extra:
        text += "\n" + render("ship_fragile", extra=extra, reading=render("ship_choice_" + reading))
    if bypass:
        total += bypass
        text += "\n" + render("battle_extra", amount=bypass)
    return suit["ap"], total, text + "\n" + render("ship_total", old=row["mdmg"], new=total)


def reminder(item, *, preview=False):
    """Keep the two exposures separate (SBT 4, 35 and PSG 32)."""
    text = ships.effect_text(item, preview=preview)
    if "smoke" in item:
        if content().combat:
            text += "\n" + render("ship_burn_route")
        text += "\n" + render("ship_smoke_route", hazard=item["smoke"])
    return text


def damage_mark(plus, minus):
    return render("ship_cancelled") if plus and minus else "[+]" if plus else "[−]" if minus else ""


def dice_preview(row, dice, plus, minus, extra=0, reading=None, *, enemy=False):
    """Preview net totals without capping damage at the final tracker threshold."""
    mark = damage_mark(plus, minus)
    low, high = bounds(dice)
    minimum = hull(row, low, extra, reading)[1]
    maximum = hull(row, high, extra, reading)[1]
    yield render("ship_throw", dice=" ".join(filter(None, (dice, mark))), hull=row["hull"], mdmg=row["mdmg"],
                 totals=str(minimum) if minimum == maximum else f"{minimum}–{maximum}")
    if extra:
        yield render("ship_fragile", extra=extra, reading=render("ship_choice_" + reading))
    if minimum == row["mdmg"]:
        yield render("ship_zero" if row["hull"] else "ship_no_damage")
    threshold = len(content().ships["megadamage"]) - 1
    describe = ships.effect_text if enemy else reminder
    for i in range(max(row["mdmg"] + 1, minimum), min(maximum + 1, threshold)):
        yield f"{i} · {describe(ships.effect(i), preview=True)}"
    if maximum >= threshold:
        warning = render("ship_loss_certain" if minimum >= threshold else "ship_loss_possible")
        yield f"{threshold}+ · {warning} · {describe(ships.effect(threshold), preview=True)}"


def damage(call, row, data):
    amount, dice = data["amount"], (data["dice"] or "").lower().strip()
    plus, minus = data["advantage"], data["disadvantage"]
    if not data.get("hit_test") and (why := invalid_hit(data, dice)):
        return refuse(why)
    if data.get("reading") == "shield":
        from moshbot import fittings
        return fittings.shield(call, row, data)
    row = upkeep.effective(call.tx, row)
    extra = sum(e["amount"] for _, e in upkeep.effects(row, "fragile"))
    reading = data.get("reading")
    if extra and reading not in ("before", "after"):
        return refuse("ship_reselect")
    reason = escape(data["reason"]) if data["reason"] else ""
    if reason.startswith("↳ "):
        reason = render("ship_reason", reason=reason)
    lines = [reason] if reason else []
    if data.get("note"):
        lines.append(data["note"])
    if row["base"]["hull"] != row["hull"]:
        lines.append(render("ship_capped", base=row["base"]["hull"], now=row["hull"]))
    edge = int(plus) - int(minus)
    if dice:
        if call.confirmed:
            mark = damage_mark(plus, minus)
            hit = dict(damage=dice, edge=edge)
            attacks.damage(call, hit, {})
            amount = hit["amount"]
            lines.append(f'{dice} {mark} · {attacks.damage_dice(hit)} = {amount}')
        else:
            lines.extend(dice_preview(row, dice, plus, minus, extra, reading))
    if amount is not None:
        left, total, note = hull(row, amount, extra, reading, bypass=data.get("bypass", 0))
        if total > ships.FIELDS["mdmg"]:
            return refuse("ship_range", field="mdmg", maximum=ships.FIELDS["mdmg"])
        lines.append(note)
        item = ships.effect(total)
        if total != row["mdmg"]:
            lines.append(reminder(item, preview=not call.confirmed))
    if upkeep.other_dice(row) and (dice or total != row["mdmg"] and ("chance" in item or "dice" in item)):
        lines.append(render("ship_other_dice"))
    players, hires = ships.aboard(call.tx, row)
    if not call.confirmed:
        return preview(row, "\n".join(lines), aboard=list(players | hires), tracker=content().ships["megadamage"])
    if left != row["hull"]:
        update(call, "hull", left)
    update(call, "mdmg", total)
    owners = []
    if total > row["mdmg"]:
        consequences(call, row, item, lines, players, hires, owners)
        if item.get("code") != "destroyed":
            lines.append(render("ship_due" if upkeep.installed() else "ship_report_manual", ship=call.character))
    notify = pings.RollCall(owners)
    if warning := crew.call_overflow(notify):
        lines.append(warning)
    ships.record(call, row, "damage", "\n".join(lines), operation="hit" if total > row["mdmg"] else "absorbed")
    return Outcome("done", notify=notify)


def effect_dice(call, item, lines):
    code = item.get("code")
    if "chance" in item:
        face = call.dice(1, 100)[0] % 100
        lost = face < item["chance"]
        key = ("ship_wipe" if lost else "ship_kept") if code == "navigation_offline" else "ship_chance"
        lines.append(render(key, face=face, chance=item["chance"], result=render("ship_trigger" if lost else "ship_miss")))
    if "dice" in item:
        pool = item["dice"]
        lines.append(throw(call, pool) + " " + pool["unit"])


def consequences(call, row, item, lines, players, hires, owners):
    effect_dice(call, item, lines)
    code = item.get("code")
    if code == "life_support":
        count = ships.headcount(row, players, hires)
        if content().care and row["upper"] and count <= 999999:
            if row["upper"] != row["crew_capacity"]:
                lines.append(render("ship_rounding"))
            for capacity in range(row["crew_capacity"], row["upper"] + 1):
                lines.append(render("ship_air", capacity=capacity, people=count) if capacity else render("ship_air_zero"))
        else:
            lines.append(render("ship_air_manual"))
    if code == "hull_breach":
        save = content().ships["rules"]["breach_save"]
        for n in players:
            kind = content().ships["rules"].get("explosion", "fire")
            ready = content().combat and kind in content().combat["wounds"]
            consequence = render("ship_breach_effect" if ready else "ship_breach_manual_effect", sheet=n, kind=kind)
            note = render("ship_breach" if ready else "ship_breach_manual", sheet=n,
                          save=content().saves[save], consequence=consequence)
            event = call.journal.event("call", n, lines=(Line("call", None, note),))
            owner = campaigns.player(call.tx, call.campaign, n)
            block = render("ship_breach_for", owner=owner, note=note)
            crew.ask(call, event, save, character=n, note=note,
                     ship_call=dict(block=block, consequence=consequence))
            owners.append(owner)
            lines.append(block)
        if not players:
            lines.append(render("ship_no_calls"))
        if hires or row["others"]:
            lines.append(render("ship_manual_body"))
