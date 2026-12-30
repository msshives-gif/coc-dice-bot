"""Outfitting, recorded deltas and equipment in use. SBT 5, 28–30."""
import json

from engine.table.outcomes import refuse
from engine.table.records import Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape
from moshbot import cards, economy, ship_moves, ships, upkeep
from moshbot.economy_content import MAX


def listed(name):
    for item in (economy.installed() or {}).get("fittings", ()):
        if any(name.casefold() == k.casefold() for k in (item["name"], *item.get("aliases", ()))):
            return item


def inventory(tx, n):
    return tx.execute("SELECT i.*,f.changes,f.reading FROM mosh_ship_items i "
                      "LEFT JOIN mosh_ship_fittings f USING(item_id) WHERE i.character_id=? ORDER BY item_id",
                      (n,)).fetchall()


def matched(item):
    row = listed(item["name"])
    if row and (row["kind"] == "weapon") == (item["kind"] == "weapon"):
        return row


def equipped(tx, n):
    if economy.installed():
        for item in inventory(tx, n):
            if item["reading"] != "name_only" and (spec := matched(item)):
                yield item, spec


def special(tx, n, code):
    return next((i for i, spec in equipped(tx, n) if spec.get("effect", {}).get("code") == code), None)


def notes(tx, n, topic=None):
    lines = []
    for item, spec in equipped(tx, n):
        if spec.get("reminder") and (topic is None or spec["topic"] == topic):
            lines.append(escape(item["name"]) + " · " + spec["reminder"])
    return list(dict.fromkeys(lines))


def rest(call, applied, manual):
    ship = ships.berth(call.tx, call.character)
    if ship and ship["campaign_id"] == call.campaign and not ships.state(ship):
        n = ship["character_id"]
        model = (economy.installed() or {}).get("rest_model")
        if model and ship["source"] == "list" and ship["model"] == model["name"]:
            manual.append(render("eco_model_rest", model=escape(model["name"]), extra=model["extra"],
                                 sheet=call.character))
        manual.extend(notes(call.tx, n, "rest"))
        if item := special(call.tx, n, "rest_sign"):
            applied.append(render("eco_rest", item=escape(item["name"]), ship=ships.title(ship)))
            return True
    return False


def needs_price(row, spec, factor=1):
    return spec["price"] is None or not row["class"] or spec["price"] * row["class"] * factor > MAX


def space(tx, row, kind, *, spent=0):
    group, field = slot(kind)
    used = len(ships.items(tx, row["character_id"], group)) - spent
    effective = row if "base" in row.keys() else upkeep.effective(tx, row)
    return used, effective[field]


def prerequisite(kind, used, limit):
    if used < limit:
        return ""
    group, field = slot(kind)
    action = render("eco_make_space_" + group) if limit else render("eco_no_capacity", field=ships.field_name(field))
    return render("eco_full", field=ships.field_name(field), action=action)


def fits_battle(row, weapon):
    base = row["base"] if "base" in row.keys() else row
    return base["battle"] + weapon["bonus"] <= ships.FIELDS["battle"]


def printable(name):
    return name == name.strip() == escape(name) and cards.valid_text(name, 40) and "@" not in name


def arm_route(tx, row):
    if why := prerequisite("weapon", *space(tx, row, "weapon")):
        return why
    weapons = [item for item in economy.installed()["fittings"] if item["kind"] == "weapon"]
    if not weapons:
        return render("eco_arm_custom", limit=ships.FIELDS["battle"])
    # Give one usable example per pricing method, even for a mixed catalogue.
    examples = {}
    for item in weapons:
        if fits_battle(row, item):
            examples.setdefault(needs_price(row, item), item["name"])
    if not examples:
        return render("eco_battle_limit", limit=ships.FIELDS["battle"])
    if not all(printable(name) for name in examples.values()):
        return render("eco_arm_manual")
    return "\n".join(render("eco_arm", ship=row["character_id"], name=name,
                            extra=render("eco_agree") if agreed else "") for agreed, name in examples.items())


def award(tx, row, kind, *, confirmed):
    if why := prerequisite(kind, *space(tx, row, kind)):
        return render("eco_keep_award", kind=kind, why=why)
    if not confirmed:
        return render("eco_award_space", kind=kind)
    for spec in economy.installed()["fittings"]:
        if spec["kind"] != kind or not printable(spec["name"]):
            continue
        values = changes(row, spec, "", [], None)
        if all(k == "output" or v <= ships.FIELDS[k] for k, v in values.items()):
            return render("eco_upgrade", ship=row["character_id"], kind=kind, name=spec["name"])
    return render("eco_keep_award", kind=kind, why=render("eco_no_example"))


def shield(call, row, data):
    item = special(call.tx, call.character, "ignore_hit")
    if not item:
        return refuse("eco_stale")
    spec = matched(item)
    name = escape(spec["name"])
    body = render("eco_spent", name=name)
    if why := prerequisite(spec["kind"], *space(call.tx, row, spec["kind"], spent=1)):
        body += "\n" + why
    elif not printable(spec["name"]):
        body += "\n" + render("eco_replace_manual")
    elif call.confirmed:
        extra = render("eco_agree") if needs_price(row, spec) else ""
        body += "\n" + render("eco_replace", name=name, ship=call.character, extra=extra)
    if data.get("hit_test"):
        detail = data["note"]
    else:
        detail = str(data.get("dice") or data["amount"])
        if data.get("reason"):
            detail += " · " + render("ship_reason", reason=escape(data["reason"]))
    text = detail + "\n" + body
    if not call.confirmed:
        return ship_moves.preview(row, text, item=item["item_id"])
    call.tx.execute("DELETE FROM mosh_ship_items WHERE item_id=?", (item["item_id"],))
    ships.record(call, row, "damage", text, operation="absorbed")
    return Outcome("done")


def slot(kind):
    return ("weapon", "hardpoints") if kind == "weapon" else ("upgrade", "upgrade_slots")


def readings(tx, row, data):
    if data.get("operation") != "install":
        return
    spec = listed((data.get("item") or "").strip())
    if not spec or spec["kind"] == "weapon" or prerequisite(spec["kind"], *space(tx, row, spec["kind"])):
        return
    items = inventory(tx, row["character_id"])
    repeat = any(matched(i) == spec for i in items)
    effect = spec.get("effect", {})
    choices = []
    if effect.get("code") == "capacity":
        field = effect["field"]
        old = row[field]
        limit = effect["per"] * row["class"]
        gain = data.get("increase") or limit
        total = max(old, limit)
        if gain > limit:
            return
        if old and limit:
            choices = [("extend", render("eco_extend", field=ships.field_name(field), old=old, new=old + gain, limit=limit),
                        old + gain > ships.FIELDS[field])]
            if not data.get("increase") and (not repeat or total > old):
                choices.insert(0, ("target", render("eco_target", field=ships.field_name(field), old=old, new=total),
                                   total > ships.FIELDS[field]))
            if repeat and not data.get("increase"):
                choices.append(("name_only", render("eco_name_only"), False))
            return choices if len(choices) > 1 else None
        return
    if effect.get("code") == "max_hull" and row["max_hull"] < effect["value"]:
        choices.extend(("fill", "wait"))
    elif repeat and effect.get("code") in ("jump", "max_hull"):
        if effect["code"] == "max_hull" or row["jump"] >= effect["rating"]:
            return
        choices.append("stack")
    elif repeat:
        choices.append("stack")
    if repeat:
        choices.append("name_only")
    if choices:
        return [(k, render("eco_" + k), False) for k in choices]


def changes(row, spec, reading, lines, increase):
    if reading == "name_only":
        return {}
    effect = spec.get("effect", {})
    code = effect.get("code")
    if spec["kind"] == "weapon":
        return {"battle": row["battle"] + spec["bonus"]}
    if code in ("max_fuel", "score", "upgrade_slots"):
        key = effect.get("field", code)
        return {key: row[key] + effect["amount"]}
    if code == "capacity":
        key = effect["field"]
        limit = effect["per"] * row["class"]
        if increase or reading == "extend":
            return {key: row[key] + (increase or limit)}
        return {key: max(row[key], limit)}
    if code in ("class_step", "hardpoint"):
        key = "class" if code == "class_step" else "hardpoints"
        return {key: row[key] + 1}
    if code == "jump":
        return {"jump": max(row["jump"], effect["rating"])}
    if code == "max_hull":
        maximum = max(row["max_hull"], effect["value"])
        new = {"max_hull": maximum}
        if reading == "fill":
            new["hull"] = row["hull"] + maximum - row["max_hull"]
        return new
    if code == "output_step":
        if output := dict(effect["steps"]).get(row["output"]):
            return {"output": output}
        lines.append(render("eco_output", ship=row["character_id"]))
    return {}


def numbers(call, row, values, lines, removing=None):
    n = call.character
    updated = dict(row) | values
    for field, value in values.items():
        if field != "output":
            low, high = 0, ships.FIELDS[field]
            if field in ship_moves.PAIRS:
                high = updated[ship_moves.PAIRS[field]]
            for k, limit in ship_moves.PAIRS.items():
                if field == limit:
                    low = updated[k]
            for kind, limit in ship_moves.ITEMS.items():
                if field == limit:
                    low = len(ships.items(call.tx, n, kind[:-1])) - int(removing == kind[:-1])
            if not low <= value <= high:
                if field == "max_hull" and 0 <= value < low:
                    return refuse("eco_clear_max_hull", ship=n, amount=value-low)
                clear = 0 <= value < low and field in ("max_fuel", "upgrade_slots", "hardpoints")
                return refuse("eco_bounds", field=ships.field_name(field), low=low, high=high, new=value,
                              route=render("eco_clear_" + field if clear else "eco_check_limits"))
        if row[field] != value:
            lines.append(render("roll_change", field=ships.field_name(field), old=row[field], new=value))
    return None


def write(call, values):
    # Lower current Hull before lowering its maximum. Raise the ceiling first on installation.
    order = list(values)
    if "hull" in values and "max_hull" in values:
        order = ["max_hull", "hull"]
        if values["max_hull"] < ships.card(call.tx, call.character)["max_hull"]:
            order.reverse()
    for field in order:
        ship_moves.update(call, field, values[field])


RAISED = ("jump", "max_hull", "crew_capacity", "cryopods")


def raised(item):
    if item["changes"] is None or item["reading"] == "name_only":
        return
    for key in json.loads(item["changes"]):
        if key in RAISED:
            return key
    # Older installations with zero gain recorded an empty delta.
    effect = (matched(item) or {}).get("effect", {})
    if effect.get("code") in ("jump", "max_hull", "capacity"):
        return effect.get("field", effect["code"])


def later_upgrade(item, items):
    key = raised(item)
    if key:
        return next((i for i in reversed(items) if i["item_id"] > item["item_id"] and raised(i) == key), None)


def remove(call, row, data, items):
    raw = (data["item"] or "").strip().lstrip("#")
    item = next((i for i in items if str(i["item_id"]) == raw), None)
    if not item or any(data.get(k) is not None for k in ("price", "bonus", "kind")):
        return refuse("eco_entry")
    lines = [render("eco_remove", name=escape(item["name"]), entry=raw)]
    values = {}
    if item["changes"] is None:
        lines.append(render("eco_legacy", ship=call.character))
    else:
        if later := later_upgrade(item, items):
            return refuse("eco_reverse", field=ships.field_name(raised(item)), entry=later["item_id"], name=escape(later["name"]),
                          ship=call.character)
        delta = json.loads(item["changes"])
        if "max_hull" in delta:
            before, after = delta["max_hull"]
            old, new = delta.get("hull", (0, 0))
            # Removal also reverses the original fill, if the table chose one.
            allowed = before + new - old
            if before != after and row["hull"] > allowed:
                return refuse("eco_clear_max_hull", ship=call.character, amount=allowed-row["hull"])
        for field, (before, after) in delta.items():
            if field in RAISED and before != after and row[field] != after:
                return refuse("eco_restore", field=ships.field_name(field), option=field.replace("_", " "),
                              expected=after, amount=after-row[field], ship=call.character)
            if field == "output":
                if row[field] != after:
                    return refuse("eco_order", ship=call.character, output=after)
                values[field] = before
            else:
                values[field] = row[field] - (after - before)
                if field == "hull" and values[field] < 0:
                    values[field] = 0
                    lines.append(render("eco_floor"))
    if why := numbers(call, row, values, lines, item["kind"]):
        return why
    text = "\n".join(lines)
    if not call.confirmed:
        return ship_moves.preview(row, text, entry=item["item_id"])
    write(call, values)
    call.tx.execute("DELETE FROM mosh_ship_items WHERE item_id=?", (item["item_id"],))
    if item["kind"] == "weapon" and economy.can_arm(call.tx, row):
        from moshbot import resupply
        if resupply.state(call.tx, call.character) != "ready":
            text += "\n" + resupply.route(call.tx, row)
    return text


def price_for(call, row, spec, price, items, lines):
    level = row["class"]
    rate = spec["price"]
    factor = 1
    effect = spec.get("effect", {})
    if effect.get("code") == "hardpoint":
        count = sum("hardpoints" in json.loads(i["changes"]) for i in items if i["changes"])
        factor = effect["factor"] ** count
        if count:
            lines.append(render("eco_escalate", count=count, factor=effect["factor"]))
    agreed = needs_price(row, spec, factor)
    if price is None:
        if agreed:
            return refuse("eco_price", item=escape(spec["name"]))
        price = rate * level * factor
        lines.append(render("eco_rate", rate=economy.money(rate), level=level, factor=factor))
    else:
        if not agreed:
            lines.append(render("eco_override", listed=economy.money(rate * level * factor), price=economy.money(price)))
        lines.append(render("eco_typed" if price else "eco_paid"))
    if price:
        lines.append(economy.bill(call, price, "weapons" if spec["kind"] == "weapon" else "upgrades"))
    return price


def fit(call, row, data):
    from moshbot import resupply
    items = inventory(call.tx, call.character)
    increase = data.get("increase")
    if data["operation"] == "remove":
        if increase:
            return refuse("eco_capacity_only")
        return remove(call, row, data, items)
    if data["operation"] == "resupply":
        return resupply.buy(call, row, data, items)
    name = (data["item"] or "").strip()
    if not name or not cards.valid_text(name, 40) or "@" in name:
        return refuse("eco_item")
    kind, bonus = data["kind"], data["bonus"]
    spec = listed(name)
    if not spec:
        if not kind or (kind == "weapon") != (bonus is not None):
            return refuse("eco_item")
        spec = dict(name=name, kind=kind, bonus=bonus or 0, price=None)
    elif kind and kind != spec["kind"] or bonus is not None and bonus != spec.get("bonus"):
        return refuse("eco_listed")
    effect = spec.get("effect", {})
    if increase:
        if effect.get("code") != "capacity":
            return refuse("eco_capacity_only")
        maximum = effect["per"] * row["class"]
        if increase > maximum:
            return refuse("ship_range", field="increase", maximum=maximum)
    group, field = slot(spec["kind"])
    count, maximum = space(call.tx, row, spec["kind"])
    if why := prerequisite(spec["kind"], count, maximum):
        return refuse("eco_unavailable", why=why)
    if group == "weapon" and not fits_battle(row, spec):
        return refuse("eco_battle_limit", limit=ships.FIELDS["battle"])
    lines = [render("eco_fit", name=escape(spec["name"]), kind=spec["kind"], field=ships.field_name(field),
                    slot=count+1, maximum=maximum)]
    price = price_for(call, row, spec, data["price"], items, lines)
    if isinstance(price, Outcome):
        return price
    if "port" in spec:
        lines.append(render("eco_time", port=spec["port"], time=spec["time"]))
    else:
        lines.append(render("eco_custom"))
    reading = data.get("reading", "")
    choices = readings(call.tx, row, data)
    if choices and reading not in {k for k, _, _ in choices} or reading and not choices:
        return refuse("eco_stale")
    if increase:
        reading = "extend"
    if reading:
        lines.append(render("ship_choice_" + reading))
    values = changes(row, spec, reading, lines, increase)
    if reading == "name_only" or values and all(row[k] == v for k, v in values.items()):
        lines.append(render("eco_no_gain"))
    if why := numbers(call, row, values, lines):
        return why
    text = "\n".join(lines)
    if not call.confirmed:
        return ship_moves.preview(row, text, spec=spec)
    write(call, values)
    event = ships.record(call, row, "fit", text)
    item = call.tx.execute("INSERT INTO mosh_ship_items(character_id,kind,name,bonus) VALUES(?,?,?,?)",
                           (call.character, group, spec["name"], spec.get("bonus", 0))).lastrowid
    delta = json.dumps({k: [row[k], v] for k, v in values.items()})
    call.tx.execute("INSERT INTO mosh_ship_fittings(item_id,name,changes,price,event_id,reading) VALUES(?,?,?,?,?,?)",
                    (item, spec["name"], delta, price, event, reading))
    return Outcome("done")
