"""One stores state, with weapon use evidenced by the recorded Battle check (SBT 30, 35)."""
from engine.table.outcomes import refuse
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed as escape
from moshbot import economy, fittings, ship_moves, ships
from moshbot.economy_content import MAX


def state(tx, n):
    return economy.terms(tx, n)["resupply"] if economy.installed() else "ready"


def firing(tx, n, opening):
    """Match the shooter, never the victim. A recorded miss can leave no hit (112)."""
    if tx.execute("""
        SELECT 1 FROM tests t JOIN test_versions v USING(test_id)
        LEFT JOIN mosh_ship_hits h USING(test_id)
        WHERE t.character_id=? AND t.subject='ship'
        AND (h.open_event=? OR json_extract(v.record,'$.open_event')=?) LIMIT 1
    """, (n, opening, opening)).fetchone():
        return True
    tracked, opened = tx.execute("SELECT json_extract(lines,'$[0].asked'),created_at FROM events "
                                 "WHERE event_id=?", (opening,)).fetchone()
    if tracked == "open_tracked":
        return False
    # Only one engagement can be open. A tie with opening is ambiguous on older saves.
    if tx.execute("""
        SELECT 1 FROM tests t JOIN test_versions v USING(test_id)
        WHERE t.character_id=? AND t.subject='ship' AND t.created_at>?
        AND json_type(v.record,'$.battle')='array' AND json_type(v.record,'$.open_event') IS NULL
        AND NOT EXISTS (SELECT 1 FROM mosh_ship_hits h WHERE h.test_id=t.test_id) LIMIT 1
    """, (n, opened)).fetchone():
        return True
    return None


def rates(row, items):
    """Use the same unpriced portion for the printed command and the purchase."""
    priced, missing = [], []
    for item in items:
        if item["kind"] != "weapon":
            continue
        rate = (fittings.matched(item) or {}).get("resupply")
        name = escape(item["name"])
        if rate is None or not row["class"]:
            missing.append(name)
        else:
            priced.append((name, rate))
    if not priced and not missing and row["source"] != "list":
        missing.append(render("eco_unlisted"))
    return priced, missing


def correction(tx, n):
    return render("eco_restore_ready", ship=n, amount=-economy.STATES.index(state(tx, n)))


def route(tx, row):
    n = row["character_id"]
    priced, missing = rates(row, fittings.inventory(tx, n))
    if not priced and not missing:
        return render("eco_unmounted", route=correction(tx, n))
    return render("eco_supply_route", ship=n, extra=render("eco_agree") if missing else "")


def transition(call, row, fight, op, lines):
    if op == "range" or not economy.installed():
        return
    n = call.character
    old = new = state(call.tx, n)
    if op == "open":
        new = {"owed": "short", "short": "empty"}.get(old, old)
    elif old == "ready":
        fired = firing(call.tx, n, fight["open_event"])
        if fired:
            new = "owed"
        elif fired is None:
            lines.append(render("eco_verify_fire", ship=n))
    if old != new and (op != "end" or call.confirmed):
        economy.save(call, "resupply", new)
    if new != "ready":
        lines.append(render("eco_" + new))
        if not ships.state(row):
            lines.append(route(call.tx, row))


def question(tx, fight):
    from moshbot import engagements
    if fight and state(tx, fight["ship_id"]) == "empty":
        target = ships.card(tx, fight["ship_id"])
        return not engagements.unarmed(tx, target)
    return False


def blocked(tx, row, data):
    n = row["character_id"]
    ready = state(tx, n) == "ready"
    if row["source"] == "list" and not ships.items(tx, n, "weapon"):
        return Msg("eco_no_weapons") if ready else Msg("eco_unmounted", route=correction(tx, n))
    if ready:
        return Msg("eco_ready")
    if data.get("increase"):
        return Msg("eco_capacity_only")
    if any(data.get(k) is not None for k in ("item", "kind", "bonus")):
        return Msg("eco_supply_args")


def buy(call, row, data, items):
    priced, missing = rates(row, items)
    lines = [render("eco_port")]
    total = 0
    for name, rate in priced:
        price = rate * row["class"]
        lines.append(f'{name} · {economy.money(rate)} × {row["class"]} = {economy.money(price)}')
        total += price
    if missing:
        if data["price"] is None:
            return refuse("eco_price", item=", ".join(missing))
        total += data["price"]
        lines.append(", ".join(missing) + " · " + render("eco_typed") + " " + economy.money(data["price"]))
    elif data["price"] is not None:
        return refuse("eco_known")
    if total > MAX:
        return refuse("ship_range", field="price", maximum=MAX)
    if total:
        lines.append(render("eco_total", total=economy.bill(call, total, "weapons")))
    text = "\n".join(lines)
    if not call.confirmed:
        return ship_moves.preview(row, text)
    economy.save(call, "resupply", "ready")
    return text
