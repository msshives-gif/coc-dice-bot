"""Owner-operator Saves (SBT 41). The public test owns the offer, a signed event settles it."""
from engine.table import contracts, pings, results
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Outcome
from engine.text.i18n import Msg, render
from moshbot import campaigns, crew, economy, fittings, rules, ship_moves, ships, upkeep
from moshbot.economy_content import MAX


def throw(call, pool, *, currency=economy.money):
    faces = call.dice(pool["dice"], pool["sides"])
    if pool["sides"] == 100:
        faces = [v % 100 for v in faces]
    total = sum(faces) * pool.get("multiplier", 1) + pool.get("add", 0)
    text = f'{ships.expression(pool)} · ({rules.dice_text(faces)})'
    if "multiplier" in pool:
        text += " × " + currency(pool["multiplier"])
    if "add" in pool:
        text += f' + {pool["add"]}'
    return total, text + " = " + (currency(total) if "multiplier" in pool else str(total))


def roll(call, row, options):
    tx, n = call.tx, call.character
    table = economy.installed()["bankruptcy"]
    current = economy.terms(tx, n)
    players, hires = ships.aboard(tx, row)
    choice = options.get("issue_choice")
    penalty = upkeep.effects(row, "all_rolls_sign")
    if penalty or choice:
        if not penalty or choice not in ("include", "business") or row["revision"] != options.get("issue_revision"):
            return refuse("eco_stale")
    test = call.journal.reserve("ship", render("eco_bankruptcy"), visibility="public")
    plus, minus = options["advantage"], options["disadvantage"]
    lines = [render("eco_timing")]
    if choice:
        lines.append(render("eco_" + choice))
        if choice == "include":
            minus = upkeep.signs(row, "bankruptcy", None, lines, plus, minus)
    edge = int(plus) - int(minus)
    faces = [x % 100 for x in call.dice(1 + abs(edge), 100)]
    target = current["bankruptcy"]
    saved = rules.check(faces, target, edge)
    if choice:
        saved["issue_choice"] = choice
    if plus and minus:
        lines.append(render("roll_cancelled"))
    saved.update(kind="ship", bankruptcy=True, name=row["name"], target=target, edge=edge, faces=faces,
                 decision=lines, reminders=[], passengers=[[k, v] for k, v in players.items()],
                 hires=ships.names(hires, str), raw_passengers=True, others=row["others"])
    if saved["passed"]:
        saved["profit"] = table["critical" if saved["critical"] else "success"]
    else:
        if saved["critical"]:
            lines.append(render("eco_bankrupt"))
        else:
            debt, rolled = throw(call, table["failure"], currency=economy.credits)
            total = current["debt"] + debt
            if total > MAX:
                return refuse("ship_range", field=render("eco_debt_field"), maximum=MAX)
            economy.save(call, "debt", total)
            contracts.revise(tx, n)
            lines.append(render("eco_borrow", roll=rolled, total=economy.credits(total)))
        lines.append(render("eco_stress"))
        if players:
            crew.ship_offer(call, test, saved, players, 1)
            saved["crew"][0]["panic"] = False
            saved["summon"] = list(dict.fromkeys(campaigns.player(tx, call.campaign, k) for k in players))
    call.journal.reading(test, saved, (), (), source="thrown")
    return Outcome("done", notify=pings.recipients(call.actor, waiting=saved.get("summon", ())))


def settled(tx, test):
    row = tx.execute("SELECT json_extract(lines,'$[0].asked') FROM events WHERE kind='ship_outcome' "
                     "AND character_id=? AND json_extract(lines,'$[0].old')=?", (test.character, test.id)).fetchone()
    return row and row[0]


def outstanding(tx, cid, n=None):
    return tx.execute("""
        SELECT count(*) FROM tests t JOIN test_versions USING(test_id)
        JOIN mosh_ships s ON s.character_id=t.character_id
        WHERE t.campaign_id=? AND s.status='active' AND (? IS NULL OR t.character_id=?) AND t.subject='ship' AND json_type(record,'$.profit')='array'
        AND NOT EXISTS (SELECT 1 FROM events e WHERE e.kind='ship_outcome' AND e.character_id=t.character_id
                        AND json_extract(e.lines,'$[0].old')=t.test_id)""", (cid, n, n)).fetchone()[0]


def ending(tx, cid):
    count = outstanding(tx, cid)
    if count:
        return render("eco_closing", count=count)


def status(tx, test, row):
    if name := settled(tx, test):
        return Msg("eco_chosen", name=name)
    if not economy.installed():
        return Msg("eco_missing")
    if not economy.owner(tx, test.character):
        return Msg("eco_owner", ship=test.character)
    if ships.state(row):
        return Msg("ship_inactive", state=ships.state(row))


def hints(tx, test, row):
    saved = test.history[0].record
    if not results.active(tx, test.campaign):
        return [render("ship_end")]
    if saved.get("profit"):
        why = status(tx, test, row)
        return [str(why) if why else render("eco_pick")]
    if not saved["critical"]:
        return [render("eco_debtors")]
    if economy.installed() and not ships.state(row):
        return [render("eco_correct", ship=test.character)]
    return []


def reward(call, row, offer, lines, reading, players):
    code, n = offer["code"], call.character
    if code == "upgrade":
        lines.append(fittings.award(call.tx, row, offer["kind"], confirmed=True))
    elif code == "repair":
        count = str(offer["count"]) if "count" in offer else throw(call, offer)[1]
        lines.append(render("eco_voucher", count=count, kind=offer["kind"]))
        if upkeep.installed():
            lines.append(render("eco_major_route" if offer["kind"] == "major" else "eco_minor_route", ship=n))
        else:
            lines.append(render("ship_no_upkeep"))
    elif code == "raise":
        amount, text = throw(call, offer)
        old = economy.terms(call.tx, n)["bankruptcy"]
        new = min(99, old + amount)
        economy.save(call, "bankruptcy", new)
        lines.extend([text, render("roll_change", field="bankruptcy", old=old, new=new)])
        if old + amount > new:
            lines.append(render("eco_ceiling", excess=old + amount - new))
    elif code == "salary":
        lines.append(render("eco_salary", roll=throw(call, offer)[1]))
    else:
        common = throw(call, offer) if reading == "shared" else None
        if common:
            lines.append(common[1])
        for sheet in players:
            value, text = common or throw(call, offer)
            lines.append(render("eco_pay", sheet=sheet, value=value, display=economy.money(value), roll="" if common else text))
        lines.append(render("eco_other_pay"))


def describe(offer):
    detail = [offer["name"]]
    if "kind" in offer:
        detail.append(offer["kind"])
    if "count" in offer:
        detail.append(str(offer["count"]))
    if "dice" in offer:
        dice = ships.expression(offer)
        if "multiplier" in offer:
            dice += " × " + economy.money(offer["multiplier"])
        detail.append(dice)
    return " · ".join(detail)


def choose(call, row, data):
    key = data["profit_test"]
    test = results.recorded_test(call.tx, key)
    if not test or test.character != call.character or test.campaign != call.campaign:
        return refuse("eco_stale")
    if why := status(call.tx, test, row):
        return refuse(why.code, **why.params)
    reading = data["reading"]
    code = "pay" if reading in ("shared", "each") else reading
    choices = test.history[0].record.get("profit", ())
    offer = next((o for o in choices if o["code"] == code), None)
    if not offer or reading == "pay":
        return refuse("eco_stale")
    lines = [render("eco_outcome", roll=test.shown, name=describe(offer))]
    players = ships.aboard(call.tx, row)[0] if code == "pay" else {}
    if code == "pay":
        lines.extend([render("ship_choice_" + reading), ships.names(players) or render("ship_empty")])
    if not call.confirmed:
        if code == "upgrade":
            lines.append(fittings.award(call.tx, row, offer["kind"], confirmed=False))
        if "dice" in offer:
            lines.append(render("eco_roll_on_confirm", dice=ships.expression(offer)))
        return ship_moves.preview(row, "\n".join(lines), players=list(players))
    if why := reward(call, row, offer, lines, reading, players):
        return why
    contracts.revise(call.tx, call.character)
    call.journal.event("ship_outcome", call.character, lines=(
        Line("ship", key, "\n".join(lines), asked=offer["name"]),))
    return Outcome("done")
