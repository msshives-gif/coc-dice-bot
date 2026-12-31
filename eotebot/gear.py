"""Carried rows. Apply worn protection per unit before counting copies (pp. 152, 168)."""
from engine.table import contracts as c
from engine.table.changes import InvalidEdit, text_edit
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.text.i18n import render
from engine.text.post_text import escape_typed
from eotebot import foundation, sheet_rows
from eotebot.content import content

FIELDS = dict(gear_name=55, encumbrance=9, quantity=9, worn=1, increase=9)


def form():
    return c.Form("gear", "section", tuple(c.FormField(key, render("hint_" + key), maximum=size)
                                           for key, size in FIELDS.items()))


def inputs(item):
    return {k: str(item["name" if k == "gear_name" else k]) for k in FIELDS}


def values(tx, n, revision, keys, purpose):
    if purpose != "edit" or not content().gear:
        return
    rows = [(None, {k: "" for k in FIELDS})]
    rows.extend((i, inputs(item)) for i, item in sheet_rows.rows(tx, n, "gear").items())
    for number, fields in rows:
        for k, v in fields.items():
            if keys is None or k in keys:
                yield c.Value(k, v, v, revision, row=number, ops={"set": c.Bounds()})


def weight(item, book):
    return max(0, item["encumbrance"] - (book["reduction"] if item["worn"] else 0))


def totals(book, score, items, weapons_load):
    load = weapons_load + sum(weight(item, book) * item["quantity"] for item in items)
    limit = book["base"] + score + sum(item["increase"] * item["quantity"] for item in items)
    return load, limit, max(0, load - limit)


def carried(tx, n, score, items):
    load, = tx.execute("SELECT coalesce(sum(encumbrance),0) FROM eote_weapons WHERE character_id=?", (n,)).fetchone()
    return totals(content().gear, score, items, load)


def has_load(tx, n):
    return tx.execute(
        "SELECT 1 FROM eote_weapons WHERE character_id=? AND encumbrance>0 "
        "UNION ALL SELECT 1 FROM eote_gear WHERE character_id=? AND encumbrance>0 LIMIT 1",
        (n, n)).fetchone() is not None


def penalty(tx, n, key):
    from eotebot import sheet
    book = content().gear
    if content().skills[key]["characteristic"] not in book["affected"]:
        return 0
    score = sheet.scores(tx, n)[book["stat"]]
    return carried(tx, n, score, sheet_rows.rows(tx, n, "gear").values())[2]


def sections(tx, row, lines):
    from eotebot import sheet
    book = content().gear
    if not book:
        return
    n = row["character_id"]
    score = sheet.scores(tx, n).get(book["stat"])
    items = sheet_rows.rows(tx, n, "gear")
    load, limit, excess = carried(tx, n, score or 0, items.values())
    notes = [render("gear_total", load=load, limit=limit) if score else render("gear_stat", load=load)]
    if score and excess:
        names = ", ".join(content().characteristics[k] for k in book["affected"])
        notes.append(render("gear_over", n=excess, stats=names))
        if excess >= score:
            notes.append(render("gear_move"))
    lines.extend(notes)
    rows = tuple(c.Row(i, escape_typed(r["name"]), render(
        "gear_row", item=escape_typed(r["name"]), count=r["quantity"], weight=weight(r, book),
        worn=render("gear_worn") if r["worn"] else "", paid=r["paid"], increase=r["increase"]))
        for i, r in items.items())
    title = render("gear_title")
    yield c.Section("gear", title, rows, form="gear", add=render("gear_add"), remove=render("gear_remove"),
                    pick="gear" if book["items"] else "", pick_label=render("gear_list"), heading=title,
                    intro=render("gear_manual"), footer="\n".join(notes), empty=render("gear_empty"))


def describe(item, guided=False):
    line = render("gear_price", weight=item["encumbrance"], price=item["price"], increase=item["increase"])
    if item["kind"] == "armour":
        line += render("build_armour" if guided else "gear_armour", soak=item["soak"], defence=item["defence"])
    return line


def picks(guided=False):
    items = (content().gear or {}).get("items", {})
    return c.Picks(tuple(c.Entry(k, v["label"], describe(v, guided)) for k, v in items.items()),
                   title=render("gear_list"), note=render("build_cost_edit" if guided else "gear_manual"))


def card(entry, guided=False):
    item = (content().gear or {}).get("items", {}).get(entry)
    if item:
        return c.Card((describe(item, guided), render("build_free" if guided else "gear_manual")),
                      (("pay", render("gear_pay")), ("take", render("gear_free"))))


def edit(call, fields):
    from eotebot import sheet
    if not content().gear or sheet.sheet(call.tx, call.character)["variant"] != "eote":
        return refuse("gear_missing")
    number = fields[0].row if fields else None
    old = sheet_rows.rows(call.tx, call.character, "gear").get(number)
    if number and not old:
        return refuse("gear_gone")
    data = inputs(old) if old else {}
    try:
        for field in fields:
            if field.key not in FIELDS or field.row != number:
                return refuse("sheet_invalid")
            data[field.key] = text_edit(field, FIELDS[field.key])
    except InvalidEdit:
        return refuse("gear_invalid")
    name = data.get("gear_name", "")
    if data.keys() != FIELDS.keys() or not name.strip():
        return refuse("gear_invalid")
    del data["gear_name"]
    if any(not v.isascii() or not v.isdecimal() for v in data.values()) or not int(data["quantity"]) or data["worn"] not in ("0", "1"):
        return refuse("gear_invalid")
    return save(call, dict(name=name, **{k: int(v) for k, v in data.items()}), old)


def save(call, item, old=None, *, code=None, price=0):
    tx, n = call.tx, call.character
    lines = []
    values = tuple(item[k] for k in ("name", "encumbrance", "quantity", "worn", "increase"))
    if old:
        number = old["gear_id"]
        tx.execute("UPDATE eote_gear SET name=?,encumbrance=?,quantity=?,worn=?,increase=? WHERE gear_id=?",
                   (*values, number))
    else:
        number = tx.execute("INSERT INTO eote_gear(character_id,code,name,encumbrance,quantity,worn,increase,paid) "
                            "VALUES(?,?,?,?,?,?,?,?)", (n, code, *values, price)).lastrowid
        if price:
            balance, = tx.execute("SELECT credits FROM eote_sheets WHERE character_id=?", (n,)).fetchone()
            tx.execute("UPDATE eote_sheets SET credits=credits-? WHERE character_id=?", (price, n))
            lines.append(Line("credits", balance, balance-price))
    lines.extend(Line(k, inputs(old)[k] if old else None, v, row=number) for k, v in inputs(item).items())
    c.revise(tx, n)
    call.journal.event("gear", n, lines=tuple(lines))
    return sheet_done(n)


def change(call, change):
    from eotebot import sheet
    from engine.table.records import Need, Outcome
    tx, n = call.tx, call.character
    row = sheet.sheet(tx, n)
    book = content().gear
    if not book or row["variant"] != "eote":
        return refuse("gear_missing")
    if change.kind == "remove":
        number = change.data.get("row")
        old = sheet_rows.rows(tx, n, "gear").get(number)
        if not old:
            return refuse("gear_gone")
        if not call.confirmed:
            text = render("gear_drop", name=escape_typed(old["name"]), quantity=old["quantity"])
            return Outcome("needs", need=Need(("gear",), text, {"revision": row["revision"]}))
        tx.execute("DELETE FROM eote_gear WHERE gear_id=?", (number,))
        c.revise(tx, n)
        call.journal.event("gear", n, lines=(Line("gear_name", old["name"], None, row=number),))
        return sheet_done(n)
    code = change.data.get("entry")
    if change.kind not in ("pay", "take") or code not in book["items"]:
        return refuse("gear_gone")
    item = book["items"][code]
    price = item["price"] if change.kind == "pay" else 0
    if price > row["credits"]:
        return refuse("gear_short", price=price, have=row["credits"])
    if not call.confirmed:
        guided = (foundation.draft(tx, n) or {}).get("applied")
        text = render("build_buy" if guided else "gear_ask", item=item["label"], price=price, left=row["credits"]-price)
        if guided and change.kind == "take":
            text += "\n" + render("build_cost_edit")
        return Outcome("needs", need=Need(("gear",), text, {"book": book["digest"]}))
    return save(call, dict(name=item["label"], encumbrance=item["encumbrance"], quantity=1, worn=0,
                           increase=item["increase"]), code=code, price=price)
