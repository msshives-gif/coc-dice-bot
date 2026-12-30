"""PSG 6, 18 and WOM 48–50. The journal is also the credit ledger."""
import json

from engine.table import pings
from engine.storage.channel_links import linked_to_campaign
from engine.table import contracts as c, results
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot import campaigns, crew
from moshbot.content import content


COLUMNS = ("credits", "debtors", "survived", "response")


def floor_refusal(tx, n, proposed):
    if tx.execute("SELECT 1 FROM campaign_cast WHERE character_id=? AND status='active'", (n,)).fetchone():
        old, = tx.execute("SELECT minimum FROM mosh_sheets WHERE character_id=?", (n,)).fetchone()
        return refuse("dock_floor", sheet=n, amount=proposed - old)
    return refuse("dock_solo_floor", sheet=n)


def account(tx, n):
    row = tx.execute("SELECT * FROM mosh_accounts WHERE character_id=?", (n,)).fetchone()
    return dict(row) if row else dict(credits=0, debtors=0, survived=0, response=None)


def store(tx, n, values):
    tx.execute("INSERT INTO mosh_accounts VALUES(?,?,?,?,?) ON CONFLICT(character_id) DO UPDATE SET "
               "credits=excluded.credits,debtors=excluded.debtors,survived=excluded.survived,response=excluded.response",
               (n, *(values[k] for k in COLUMNS)))


def contribution(tx, n):
    row = tx.execute("SELECT debtors - coalesce(absorbed,0) FROM mosh_accounts "
                     "LEFT JOIN mosh_debt_relief USING(character_id) WHERE character_id=?", (n,)).fetchone()
    return row[0] if row else 0


def protect(tx, n, count, points):
    if count == points:
        tx.execute("DELETE FROM mosh_debt_relief WHERE character_id=?", (n,))
    else:
        tx.execute("INSERT OR REPLACE INTO mosh_debt_relief VALUES(?,?)", (n, count - points))


def ledger(tx, n):
    entries = []
    for kind, actor, when, raw in tx.execute(
            "SELECT kind,actor,created_at,lines FROM events WHERE character_id=? AND kind IN "
            "('create','finish','funds','pay','booking','study','wage_charge') ORDER BY event_id DESC", (n,)):
        for item in json.loads(raw):
            if item["key"] == "credits":
                label = (render("pdf_opening", amount=item["new"]) if kind == "create"
                         else credit_text(Line(**item)))
                entries.append(c.Row(len(entries)+1, label[:70], f"<@{actor}> · <t:{when}> · {label}"))
    opening = tx.execute("SELECT actor,created_at,character_id,json_extract(item.value,'$.new') "
                         "FROM events, json_each(events.lines) AS item WHERE events.kind='copy' "
                         "AND json_extract(item.value,'$.key')='opening' AND json_extract(item.value,'$.row')=?",
                         (n,)).fetchone()
    if opening:
        actor, when, source, balance = opening
        label = render("dock_copy", sheet=source, amount=balance)
        entries.append(c.Row(len(entries)+1, label, f"<@{actor}> · <t:{when}> · {label}"))
    title = render("dock_log")
    return c.Section("ledger", title, tuple(entries), heading=title, empty=render("dock_empty"),
                     intro=render("dock_money"))


def credit_text(line):
    return render("dock_delta", delta=f"{line.new-line.old:+}", old=line.old, new=line.new,
                  reason=escape(line.asked))


def cash(values, amount, reason):
    old = values["credits"]
    if old + amount < 0:
        return refuse("dock_short", have=old, price=-amount)
    if old + amount >= 2**63:
        return refuse("roll_limit")
    values["credits"] += amount
    return Line("credits", old, old + amount, reason)


def preview(call, data, items):
    """Bind the entire cast, seats, balances and displayed terms, even for equal totals."""
    from moshbot import warden
    labels, terms = [], []
    gm = "operation" in data
    for row, lines in items:
        n = row["character_id"]
        labels.append(render("hit_receipt", sheet=n, name=escape(row["name"]), body=warden.summary(lines)))
        seat = None
        if gm:
            seat = campaigns.Roster(call.tx).membership_revision(call.campaign, campaigns.player(call.tx, call.campaign, n))
        terms.append(dict(character=n, revision=row["revision"], seat=seat))
    if gm:
        labels.append(render("warden_public" if data["linked"] else "camp_change_unlinked"))
    text = "\n".join(labels)
    return Outcome("needs", need=Need(("dock",), text, dict(terms=text, members=terms)))


def cast(tx, cid):
    return sorted(p.character_id for p in campaigns.Roster(tx).active_participants(cid))


def change(call, data):
    from moshbot import changes, sheet
    tx, cid = call.tx, call.campaign
    op = data["move"]
    if "operation" in data and {"pay": "funds", "debt": "debtors", "score": "survived"}.get(data["operation"]) != op:
        return refuse("sheet_invalid")
    amount = data["amount"]
    why = data.get("reason", "")
    if type(amount) is not int or not amount or abs(amount) > 999999999999:
        return refuse("dock_reason")
    if op == "funds" and (not why.strip() or len(why) > 80 or not why.isprintable() or "@" in why):
        return refuse("dock_reason")
    many = data.get("operation") == "pay" and call.character is None
    targets = [p.character for p in call.journal.scope.required] if many else [call.character]
    if not targets:
        return refuse("cast_target")
    jobs = []
    for n in targets:
        row, values = sheet.sheet(tx, n), account(tx, n)
        if not row["finished"]:
            return refuse("roll_draft")
        if op == "funds":
            line = cash(values, amount, why.strip())
            if isinstance(line, Outcome):
                if many and line.why.code == "dock_short":
                    return refuse("dock_cast_short", sheet=n, have=values["credits"], price=-amount)
                return line
            lines = [line]
        elif op == "debtors":
            old = values[op]
            points = contribution(tx, n)
            floor = row["minimum"] + max(-points, amount)
            if old + amount < 0:
                return refuse("dock_one_debtor" if old == 1 else "dock_negative", count=old)
            if floor > content().rules["cap"]:
                return refuse("dock_cap", cap=content().rules["cap"])
            values[op] += amount
            lines = [Line(op, old, values[op])]
            if floor != row["minimum"]:
                lines.append(Line("minimum", row["minimum"], floor))
            row["minimum"] = floor
            if floor > row["stress"]:
                lines.append(Line("stress", row["stress"], floor))
                row["stress"] = floor
            values["points"] = max(0, points + amount)
            if values["points"]:
                lines.append(Line("dock", None, render("dock_included", points=values["points"])))
            lines.append(Line("dock", None, render("dock_debt")))
        elif op == "survived" and "operation" in data:
            if not 0 <= values[op] + amount <= sheet.SCORE_LIMIT:
                return refuse("sheet_bounds")
            lines = [Line(op, values[op], values[op] + amount)]
            values[op] += amount
        else:
            return refuse("sheet_invalid")
        jobs.append((row, lines, values))
    if not call.confirmed:
        return preview(call, data, [(row, lines) for row, lines, _ in jobs])
    for row, lines, values in jobs:
        n = row["character_id"]
        store(tx, n, values)
        if op == "debtors":
            protect(tx, n, values[op], values["points"])
        changes.save(tx, n, row, {})
        call.journal.event(data.get("operation", op), n, lines=tuple(lines), reason=why.strip())
    return Outcome("done", notify=pings.recipients(call.actor, tx=tx, changed=targets))


def closing_claims(tx, cid, character=None, *, preview=False):
    number, event = crew.session(tx, cid)
    if not event:
        return ""
    rows = tx.execute("""
        SELECT character_id,name FROM mosh_survivors JOIN characters USING(character_id)
        WHERE event_id=? AND claimed=0 AND (? IS NULL OR character_id=?) ORDER BY character_id""",
                      (event, character, character))
    sheets = [f"#{n} {escape(name)}" for n, name in rows]
    if sheets:
        return render("score_closing" if preview else "score_closed", number=number, sheets=", ".join(sheets))
    return ""


def session_offer(call, event):
    call.tx.executemany("INSERT INTO mosh_survivors(event_id,character_id) VALUES(?,?)",
                        [(event, n) for n in cast(call.tx, call.campaign)])


def claim(call, event):
    from moshbot import sheet
    tx, n = call.tx, call.character
    source = tx.execute("SELECT campaign_id FROM events WHERE event_id=? AND kind='session'",
                        (event,)).fetchone()
    if not source:
        return refuse("dock_member")
    cid = source[0]
    seat = tx.execute("SELECT claimed FROM mosh_survivors WHERE event_id=? AND character_id=?", (event, n)).fetchone()
    if (not results.active(tx, cid) or not linked_to_campaign(tx, call.channel, cid)
            or campaigns.player(tx, cid, n) != call.actor or crew.session(tx, cid)[1] != event or not seat):
        return refuse("dock_member")
    if seat[0]:
        return refuse("dock_claimed")
    values = account(tx, n)
    old = values["survived"]
    if old >= sheet.SCORE_LIMIT:
        return refuse("roll_limit")
    values["survived"] += 1
    store(tx, n, values)
    tx.execute("UPDATE mosh_survivors SET claimed=1 WHERE event_id=? AND character_id=?", (event, n))
    c.revise(tx, n)
    call.journal.event("survived", n, lines=(Line("survived", old, old+1),))
    return Outcome("done")
