"""Ship terms, quotes and transfers. SBT 2, 30, 40. Only Confirm changes stores."""
from engine.table import contracts, pings, results
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Outcome
from engine.text.i18n import Msg, render
from moshbot import campaigns, crew, ship_moves, ships
from moshbot.content import content
from moshbot.battle_content import OUTPUT
from moshbot.economy_content import EMPLOYERS, MAX

STATES = ("ready", "owed", "short", "empty")
LIMITS = dict(bankruptcy=99, debt=MAX, resupply=len(STATES)-1)


def installed():
    return (content().ships or {}).get("economy")


def terms(tx, n):
    row = tx.execute("SELECT * FROM mosh_ship_terms WHERE character_id=?", (n,)).fetchone()
    return dict(row) if row else dict(employer=None, bankruptcy=None, debt=0, resupply="ready")


def save(call, field, value):
    if field not in (*LIMITS, "employer"):
        raise ValueError(field)
    call.tx.execute(f"INSERT INTO mosh_ship_terms(character_id,{field}) VALUES(?,?) "
                    f"ON CONFLICT(character_id) DO UPDATE SET {field}=excluded.{field}", (call.character, value))


def money(n):
    for unit, size in (("mcr", 1000000), ("kcr", 1000)):
        if n >= size and n % (size // 1000) == 0:
            return f"{n / size:,.3f}".rstrip("0").rstrip(".") + unit
    return f"{n:,}cr"


def credits(n):
    return render("eco_credits", amount=f"{n:,}")


def payer(call, expense):
    employer = terms(call.tx, call.character)["employer"]
    if not employer:
        return render("eco_unset", ship=call.character)
    return render("eco_" + installed()["payers"][employer][expense], employer=employer)


def bill(call, price, expense):
    return money(price) + (" · " + payer(call, expense) if price else "")


def manifest(tx, row, warden):
    from moshbot import resupply
    n = row["character_id"]
    if not installed():
        if warden and tx.execute("""
                SELECT 1 FROM mosh_ship_terms WHERE character_id=?
                UNION ALL SELECT 1 FROM mosh_ship_fittings JOIN mosh_ship_items USING(item_id) WHERE character_id=?
                UNION ALL SELECT 1 FROM tests JOIN test_versions USING(test_id)
                    WHERE character_id=? AND json_type(record,'$.bankruptcy') IS NOT NULL LIMIT 1
        """, (n, n, n)).fetchone():
            yield render("eco_ignored_data")
        return
    current = terms(tx, n)
    if current["employer"]:
        yield render("eco_employer", employer=current["employer"])
    if current["employer"] == "owner_operator":
        yield render("eco_save", value=current["bankruptcy"])
    if current["debt"]:
        yield render("eco_debt", amount=credits(current["debt"]))
    if current["resupply"] != "ready":
        yield render("eco_" + current["resupply"])
        if not ships.state(row) and results.active(tx, row["campaign_id"]):
            yield resupply.route(tx, row)
    if warden and not ships.state(row) and results.active(tx, row["campaign_id"]) and can_arm(tx, row):
        from moshbot import fittings
        yield fittings.arm_route(tx, row)


def can_arm(tx, row):
    return (installed() and row["source"] == "list"
            and not ships.items(tx, row["character_id"], "weapon"))


def pending(tx, n):
    """Count other open ship choices. Award dialogs all refer to a single test per award."""
    return tx.execute("""
        SELECT count(*) FROM question_records
        WHERE coalesce(character_id,json_extract(snapshot,'$.terms.change.character'))=? AND status='open' AND json_valid(snapshot) AND (
            (kind='ship_reading' AND (json_extract(snapshot,'$.move')='fit'
                OR json_extract(snapshot,'$.data.subject')='bankruptcy'
                OR json_type(snapshot,'$.impacts.shield') IS NOT NULL
                OR EXISTS (SELECT 1 FROM json_each(snapshot,'$.readings')
                           WHERE json_extract(value,'$[0]')='shield')))
            OR (kind='confirm' AND json_extract(snapshot,'$.terms.change.kind')='ship' AND (
                json_extract(snapshot,'$.terms.change.data.move') IN ('fit','distress')
                OR json_extract(snapshot,'$.terms.change.data.operation') IN ('cores','siphon')
                OR json_extract(snapshot,'$.terms.change.data.field') IN ('resupply','bankruptcy','debt')
                OR json_extract(snapshot,'$.terms.change.data.reading') IN ('shield','take_hit')
                OR json_extract(snapshot,'$.terms.change.data.covered')=1
                OR json_extract(snapshot,'$.terms.change.data.output') IS NOT NULL
                OR json_extract(snapshot,'$.terms.change.data.employer') IS NOT NULL)))
    """, (n,)).fetchone()[0]


def check_options(key, data, *, helping=False):
    if key == "bankruptcy" and (helping or data.get("helper_effects") is not None or any(
            data.get(k) for k in ("purpose", "skill", "helper", "secret", "output_advantage", "output_disadvantage"))):
        return Msg("eco_options")


def blocked(tx, row, move, role, data, key):
    op = data.get("operation")
    field = (data.get("field") or "").strip().casefold()
    if not installed() and (move in ("fit", "outcome", "distress") or key == "bankruptcy"
                            or move == "fuel" and op in ("siphon", "cores") or data.get("covered")
                            or move == "adjust" and field in LIMITS
                            or move == "set" and any(data.get(k) is not None for k in ("employer", "output"))):
        return Msg("eco_missing")
    if role != "warden":
        if move == "fit" and op != "resupply":
            from moshbot import resupply
            if role != "crew" or resupply.blocked(tx, row, {}):
                return Msg("eco_warden_only_fit")
            return Msg("eco_warden_fit", route=resupply.route(tx, row))
        if move == "set" and any(data.get(k) is not None for k in ("employer", "output", "name")):
            return Msg("eco_warden_set", ship=row["character_id"])
        if data.get("source") is not None:
            return Msg("refuse_gm")
    if move == "distress" and role not in ("warden", "crew") and ships.state(row):
        return Msg("ship_living")
    if move == "adjust" and role == "warden" and field == "bankruptcy" and terms(tx, row["character_id"])["bankruptcy"] is None:
        if ships.state(row):
            return Msg("ship_inactive", state=ships.state(row))
        return Msg("eco_owner", ship=row["character_id"])
    if move == "fit" and op == "resupply" and role in ("warden", "crew"):
        from moshbot import resupply
        return resupply.blocked(tx, row, data)
    if move == "check" and key == "bankruptcy":
        if why := check_options(key, data):
            return why
        if not owner(tx, row["character_id"]):
            return Msg("eco_owner", ship=row["character_id"])
    if move == "fuel":
        source, level = data.get("source"), data.get("source_class")
        if op != "siphon" and (source is not None or level is not None):
            return Msg("eco_source")
        if op == "siphon" and source is not None and not donor(tx, row, source):
            return Msg("eco_source")


def owner(tx, n):
    data = terms(tx, n)
    return data["employer"] == "owner_operator" and data["bankruptcy"] is not None


def set_fields(call, row, data, lines):
    from moshbot import bankruptcy
    current = terms(call.tx, call.character)
    employer = data.get("employer")
    if employer and employer not in (*EMPLOYERS, "none"):
        return refuse("eco_options")
    if data.get("output") is not None:
        output = data["output"].strip().lower()
        if not OUTPUT.fullmatch(output):
            return refuse("enemy_output")
        if row["output"] != output:
            lines.append(render("roll_change", field="output", old=row["output"], new=output))
            if call.confirmed:
                ship_moves.update(call, "output", output)
    if employer and employer != (current["employer"] or "none"):
        lines.append(render("eco_employer", employer=employer))
        if call.confirmed:
            save(call, "employer", None if employer == "none" else employer)
        if employer == "owner_operator" and current["bankruptcy"] is None:
            start = installed()["bankruptcy"]["start"]
            if call.confirmed:
                value, roll = bankruptcy.throw(call, start)
                save(call, "bankruptcy", value)
                lines.append(render("eco_save", value=roll))
            else:
                lines.append(render("eco_start", roll=ships.expression(start), add=start["add"]))
    if not lines:
        return refuse("ship_same")
    text = "\n".join(lines)
    return text if call.confirmed else ship_moves.preview(row, text)


def adjust(call, row, field, amount):
    old = terms(call.tx, call.character)[field]
    if old is None:
        return refuse("eco_owner", ship=call.character)
    prior = STATES.index(old) if field == "resupply" else old
    new = prior + amount
    label = render("eco_debt_field") if field == "debt" else field
    if not 0 <= new <= LIMITS[field]:
        if field == "debt":
            return refuse("ship_bounds", field=label, low=credits(0), high=credits(LIMITS[field]), old=credits(prior))
        return refuse("ship_bounds", field=label, low=0, high=LIMITS[field], old=prior)
    value = STATES[new] if field == "resupply" else new
    text = (render("roll_change", field=field, old=credits(old), new=credits(value)) if field == "debt"
            else render("roll_change", field=field, old=old, new=value))
    if call.confirmed:
        save(call, field, value)
    if call.confirmed and field == "resupply" and value != "ready" and not ships.state(row):
        from moshbot import resupply
        text += "\n↳ " + resupply.route(call.tx, row)
    if not call.confirmed:
        return ship_moves.preview(row, text, previous=old)
    return text


def quote(call, row, amount, cores=False):
    if not installed():
        return render("ship_cost")
    prices = installed()["prices"]
    price = prices["core"] if cores else prices["fuel"].get(str(row["class"]))
    if price is None:
        return "\n" + render("eco_unpriced", level=row["class"])
    expense = "cores" if cores else "refuel"
    return "\n" + render("eco_core_quote" if cores else "eco_fuel_quote", level=row["class"], count=amount,
                          price=money(price), total=bill(call, price * amount, expense))


def donor(tx, row, n):
    from moshbot import enemies
    source = ships.card(tx, n) or enemies.card(tx, n)
    if (source and source["campaign_id"] == row["campaign_id"] and source["status"] == "active"
            and n != row["character_id"] and ("armed" not in source.keys() or enemies.settings())):
        return source


def supply(call, row, data):
    from moshbot import engagements
    amount = data["amount"]
    if not amount or data["reason"]:
        return refuse("ship_amount")
    if data["operation"] == "cores":
        new = row["cores"] + amount
        if new > ships.FIELDS["cores"]:
            return refuse("ship_range", field="cores", maximum=ships.FIELDS["cores"])
        text = render("roll_change", field="cores", old=row["cores"], new=new) + quote(call, row, amount, True)
        if not call.confirmed:
            return ship_moves.preview(row, text)
        ship_moves.update(call, "cores", new)
        return text
    n, level = data.get("source"), data.get("source_class")
    if (n is None) == (level is None):
        return refuse("eco_source")
    source = donor(call.tx, row, n) if n else None
    if source:
        level = source["class"]
        if source["fuel"] < amount:
            return refuse("eco_dry", left=source["fuel"])
    difference = level - row["class"]
    if abs(difference) > 1:
        return refuse("eco_incompatible")
    take, give = (2, 1) if difference < 0 else (1, 2) if difference else (1, 1)
    if amount % take:
        return refuse("eco_odd")
    gain = amount // take * give
    new = row["fuel"] + gain
    if new > row["max_fuel"]:
        return refuse("eco_room", maximum=(row["max_fuel"] - row["fuel"]) // give * take)
    text = render("roll_change", field="fuel", old=row["fuel"], new=new)
    details = render("eco_transfer", amount=amount, take=take, give=give, gain=gain)
    if not call.confirmed:
        if source and "armed" in source.keys():
            seal = engagements.movement(call.tx, engagements.current(call.tx, n))
            if seal and seal["status"] == "sealed":
                details += "\n" + render("eco_cancel_seal")
        if source:
            details += "\n" + render("roll_change", field=render("eco_source_tank", ship=n), old=source["fuel"], new=source["fuel"]-amount)
        return ship_moves.preview(row, details + "\n" + text, donor=source and source["revision"])
    if not source:
        ship_moves.update(call, "fuel", new)
        return details + "\n" + text + "\n" + render("eco_external")
    enemy = "armed" in source.keys()
    if enemy:
        call.tx.execute("UPDATE mosh_enemy_ships SET fuel=fuel-? WHERE character_id=?", (amount, n))
    else:
        call.tx.execute("UPDATE mosh_ships SET fuel=fuel-? WHERE character_id=?", (amount, n))
    contracts.revise(call.tx, n)
    ship_moves.update(call, "fuel", new)
    contracts.revise(call.tx, call.character)
    event = call.journal.event("ship_fuel", call.character, lines=(
        Line("ship", None, text if enemy else details + "\n" + text),
        Line("fuel", source["fuel"], source["fuel"] - amount, character=n)))
    if enemy:
        fight = engagements.current(call.tx, n)
        seal = engagements.movement(call.tx, fight)
        if seal and seal["status"] == "sealed":
            engagements.void(call.tx, fight, event)
    return Outcome("done")


def distress(call, row, data):
    table = installed()["distress"]
    players, hires = ships.aboard(call.tx, row)
    if not call.confirmed:
        return ship_moves.preview(row, render("eco_signal", die=table["die"], crew=ships.names(players) or "—"),
                                  players=list(players), table=table)
    face = call.dice(1, table["die"])[0] % table["die"]
    entry = next(e for e in table["rows"] if e["low"] <= face <= e["high"])
    lines = [render("eco_rescue", die=table["die"], face=face, name=entry["name"])]
    lines.append(ship_moves.throw(call, entry) + " " + entry["unit"] if "unit" in entry else render("eco_never"))
    owners = []
    if "save" in entry:
        save = entry["save"]
        note = content().saves[save]
        if entry.get("sign"):
            note += " · " + render("eco_minus")
        if "loss" in entry:
            note += " · " + render("eco_loss", dice=ships.expression(entry["loss"]))
        lines.append(note)
        for n in players:
            route = ""
            if "loss" in entry:
                route = "".join(render("eco_loss_route", sheet=n, field=code) for code in content().scores)
            personal = note + route
            event = call.journal.event("call", n, lines=(Line("call", None, personal),))
            owners.append(campaigns.player(call.tx, call.campaign, n))
            block = f"<@{owners[-1]}> · #{n}" + route
            crew.ask(call, event, save, character=n, note=personal, minus=bool(entry.get("sign")),
                     ship_call=dict(block=block, consequence=route.strip(), common=note))
            lines.append(block)
        lines.append(render("eco_manual_people"))
        if not players:
            lines.append(render("ship_no_calls"))
    notify = pings.RollCall(owners)
    if warning := crew.call_overflow(notify):
        lines.append(warning)
    ships.record(call, row, "distress", "\n".join(lines))
    return Outcome("done", notify=notify)
