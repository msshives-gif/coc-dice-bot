"""Explicit wage decisions. PSG 40–41, WOM 48, 50. No elapsed-time inference."""
from engine.table import pings
from engine.table import contracts
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome
from engine.text.i18n import render

from moshbot import accounts, campaigns, rules
from moshbot.content import content


OPEN = "stage='quote' AND closed_by IS NULL"


def pending(tx, n):
    return tx.execute(f"SELECT * FROM mosh_wages WHERE character_id=? AND {OPEN}", (n,)).fetchone()


def can_charge(tx, row):
    return bool(row["hirer"] and campaigns.player(tx, row["campaign_id"], row["hirer"]) == row["owner"])


def visible_owed(tx, row):
    # A private roll spends the actual flag, but only publication or a Warden release
    # retires its public reminder. Another shortfall can set a fresh flag meanwhile.
    return row["owed"] or tx.execute(
        "SELECT 1 FROM mosh_loyalty l WHERE character_id=? AND used=1 AND cleared=0 "
        "AND NOT EXISTS (SELECT 1 FROM posts WHERE about_kind='reveal' AND about_id=l.test_id "
        "AND side=0 AND part=0 AND private=0)", (row["character_id"],)).fetchone()


def terms(item):
    label = render("contract_" + item["kind"])
    if item["reading"]:
        label += " · " + render("contract_" + item["reading"])
    return render("contract_terms", label=label, months=item["months"], due=item["due"])


def summary(item, *, actions=False):
    if not item:
        return render("contract_no_pay")
    stage = item["stage"]
    if stage == "paid" and item["amount"] < item["due"]:
        stage = "partial"
    if stage == "quote":
        note = terms(item) + " · " + render("contract_pending")
        return note + " " + render("contract_review", card=item["character_id"]) if actions else note
    return terms(item) + " · " + render("contract_" + stage, amount=item["amount"])


def record(tx, n, *, since_job=False, all_steps=False):
    where = ""
    if since_job:
        where = (" AND event_id > (SELECT coalesce(max(event_id),0) FROM events "
                 "WHERE character_id=mosh_wages.character_id AND kind='contract_job')")
    items = tx.execute("SELECT * FROM mosh_wages WHERE character_id=? AND stage!='quote'" +
                       where + " ORDER BY event_id DESC", (n,))
    if not since_job and not all_steps:
        return summary(items.fetchone())
    # Group repeats so an older shortfall cannot be pushed out of a job preview.
    stats = {}
    for item in items:
        key = item["stage"]
        if key == "paid" and item["amount"] < item["due"]:
            key = "partial"
        count, amount, due = stats.get(key, (0, 0, 0))
        stats[key] = count+1, amount+item["amount"], due+item["due"]
    return "\n".join(render("contract_group", count=count, due=due,
                            stage=render("contract_" + k, amount=amount))
                     for k, (count, amount, due) in stats.items()) or render("contract_no_pay")


def close(tx, n, event):
    tx.execute(f"UPDATE mosh_wages SET closed_by=? WHERE character_id=? AND {OPEN}", (event, n))


def dropping(tx, n):
    item = pending(tx, n)
    return "\n" + render("contract_drop", amount=item["due"]) if item else ""


def roll_pool(call, pool):
    faces = call.dice(pool["dice"], pool["sides"])
    return sum(faces), f'{pool["dice"]}d{pool["sides"]} ({rules.dice_text(faces)})'


def preview(row, text, **values):
    return Outcome("needs", need=Need(("contractor",), text,
                                      dict(revision=row["revision"], text=text, **values)))


def pay(call, row, data):
    tx, n, move = call.tx, call.character, data["move"]
    opened = pending(tx, n)
    if move == "first":
        first = tx.execute("SELECT * FROM mosh_wages WHERE character_id=? AND kind='salary' "
                           "ORDER BY event_id LIMIT 1", (n,)).fetchone()
        if first:
            if first["stage"] == "quote":
                if not first["closed_by"]:
                    return refuse("contract_first_quote", card=n)
                first = tx.execute("SELECT * FROM mosh_wages WHERE event_id=?", (first["closed_by"],)).fetchone()
                if not first:
                    return refuse("contract_first_closed", card=n)
            return refuse("contract_first_used", card=n, decision=summary(first))
        if row["salary"] != data["salary"] or opened:
            return refuse("contract_changed")
    elif move in ("accept", "decline"):
        if not opened or opened["event_id"] != data["event"]:
            settled = tx.execute("SELECT w.* FROM mosh_wages q JOIN mosh_wages w ON w.event_id=q.closed_by "
                                 "WHERE q.event_id=? AND q.character_id=?", (data["event"], n)).fetchone()
            if settled:
                return refuse("contract_settled", decision=summary(settled))
            return refuse("contract_closed")
    months, amount = data.get("months"), data.get("amount")
    covered = data.get("covered", False)
    if (amount is not None and (months is not None or covered)
            or data.get("hazard") and amount is not None and not opened):
        return refuse("contract_pay_usage")
    if not covered and move != "decline" and amount != 0:
        if not can_charge(tx, row):
            return refuse("contract_absent", card=n, route=render("contract_absent_quote") if opened else "")
    dice = ""
    if opened:
        if months is not None or data.get("hazard") and opened["kind"] != "hazard":
            return refuse("contract_open", terms=terms(opened), card=n)
        item = dict(opened)
        if move == "pay" and amount is None and not covered:
            return refuse("contract_open", terms=terms(opened), card=n)
    else:
        reading = None
        hazard = data.get("hazard")
        if hazard:
            pool = content().contractors["hazard"]
            limit = pool["dice"] * pool["sides"]
            if months is None:
                months, dice = roll_pool(call, pool)
                reading = "rolled"
            elif months > limit:
                return refuse("contract_months", limit=limit)
            else:
                reading = "agreed"
        months = months or 1
        item = dict(character_id=n, months=months, due=months*row["salary"], reading=reading,
                    kind="hazard" if hazard else "salary")
    due = item["due"]
    amount = due if amount is None else amount
    if amount > due:
        return refuse("contract_excess", due=due)
    stage = "paid"
    if covered:
        stage = "covered"
    elif move == "decline" or not amount and due:
        stage, amount = "unpaid", 0
    elif move == "pay" and not opened and data.get("amount") is None:
        stage = "quote"
    item.update(stage=stage, amount=amount)
    lines = [dice, summary(item)]
    if not call.confirmed and data.get("request_event") and (not opened or opened["event_id"] != data["request_event"]):
        lines.insert(0, render("contract_requote" if opened else "contract_no_quote"))
    if stage == "quote":
        last = tx.execute("SELECT * FROM mosh_wages WHERE character_id=? ORDER BY event_id DESC LIMIT 1",
                          (n,)).fetchone()
        if last and last["stage"] == "unpaid":
            lines.insert(0, render("contract_replace", amount=last["due"]))
    if stage == "paid" and amount:
        payer = row["hirer"]
        values = accounts.account(tx, payer)
        line = accounts.cash(values, -amount, render("contract_charge", card=n, label=terms(item)))
        if isinstance(line, Outcome):
            route = render("contract_decline") if opened else ""
            return refuse("contract_short", have=values["credits"], price=amount, card=n, route=route)
        lines.append(render("contract_debit", amount=amount, sheet=payer))
    if stage == "unpaid" or amount < due:
        # PSG 19.1, 40.2. Multiple shortfalls cannot stack the same disadvantage.
        reminder = "contract_still_owed" if visible_owed(tx, row) else "contract_owed"
        lines.extend((render(reminder), render("contract_debt")))
    text = "\n".join(filter(None, lines))
    if move == "pay" and data.get("amount") is not None and not call.confirmed:
        return preview(row, text, quote=opened["event_id"] if opened else None)
    if stage == "paid" and amount:
        accounts.store(tx, payer, values)
        contracts.revise(tx, payer)
        call.journal.event("wage_charge", payer, lines=(line,))
    if stage == "unpaid" or amount < due:
        tx.execute("UPDATE mosh_contractors SET owed=1 WHERE character_id=?", (n,))
    event = call.journal.event("contract_pay", n, lines=(Line("contract", None, text),),
                               follows=opened["event_id"] if opened else None)
    if opened:
        close(tx, n, event)
    tx.execute("INSERT INTO mosh_wages(event_id,character_id,kind,stage,months,amount,due,reading) "
               "VALUES(?,?,?,?,?,?,?,?)", (event, n, item["kind"], stage, item["months"], amount, due, item["reading"]))
    contracts.revise(tx, n)
    charged = (payer,) if stage == "paid" and amount else ()
    return Outcome("done", notify=pings.recipients(call.actor, tx=tx, changed=charged))


def raise_loyalty(call, row, data):
    book = content().contractors
    extreme = data["reason"] == "extreme"
    pool = data["pool"]
    choices = {f'{p["dice"]}d{p["sides"]}': p for p in book["extreme"]}
    if extreme and pool not in choices or not extreme and pool:
        return refuse("contract_pool", choices=", ".join(choices) or "—")
    value = row["loyalty"]
    maximum = choices[pool]["dice"] * choices[pool]["sides"] if extreme else book["raise"]
    if value + maximum > 99:
        return refuse("contract_high", value=value, amount=maximum)
    if not call.confirmed:
        pay_log = record(call.tx, call.character, since_job=True)
        if quote := pending(call.tx, call.character):
            pay_log += "\n" + summary(quote)
        return preview(row, render("contract_raise", card=call.character, amount=pool or book["raise"],
                                   value=value, log=pay_log))
    amount, dice = roll_pool(call, choices[pool]) if extreme else (book["raise"], "")
    call.tx.execute("UPDATE mosh_contractors SET loyalty=? WHERE character_id=?", (value+amount, call.character))
    return "\n".join(filter(None, (dice, render("contract_increase", amount=amount, new=value+amount),
                                   render("contract_since", log=record(call.tx, call.character, since_job=True)))))
