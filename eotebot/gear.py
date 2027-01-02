"""Carried rows. Apply worn protection per unit before counting copies (pp. 152, 168)."""
from engine.table import contracts as c
from engine.table.changes import InvalidEdit, text_edit
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.text.i18n import render
from engine.text.post_text import changes, escape_typed, table_notes
from eotebot import foundation, sheet_rows
from eotebot.content import content

FIELDS = dict(gear_name=55, encumbrance=9, quantity=9, worn=1, increase=9)
WEAR = ("wear", "wear_add", "wear_best", "take_off")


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


def armour(item):
    if not content().gear:
        return
    listed = content().gear["items"].get(item["code"])
    if listed and listed["kind"] == "armour":
        return listed


def worn(items):
    # p. 207 forbids counting the same source twice, even on separate rows.
    return {r["code"]: suit for r in items if r["worn"] and (suit := armour(r))}


def soak(suits, add):
    values = [s["soak"] for s in suits.values()]
    return sum(values) if add else max(values, default=0)


def protection(row, suits, add=None):
    """pp. 168, 207 and defence errata. Typed fields only describe other sources."""
    defence = max((s["defence"] for s in suits.values()), default=0)
    armour_soak = soak(suits, row["armour_add"] if add is None else add)
    return dict(soak_extra=row["soak_extra"] + armour_soak,
                ranged=min(4, max(row["ranged"], defence)), melee=min(4, max(row["melee"], defence)))


def inventory_rows(tx, row):
    if content().gear and row["variant"] == "eote":
        return sheet_rows.rows(tx, row["character_id"], "gear")
    return {}


def current(tx, row):
    return protection(row, worn(inventory_rows(tx, row).values()))


def totals_shown(row, suits, base, add=None):
    values = protection(row, suits, add)
    extra = values.pop("soak_extra")
    return dict(soak=base + extra if base is not None else f"+{extra}", **values)


def different_totals(suits):
    return soak(suits, True) != soak(suits, False)


def options(held, suits, add):
    suit = armour(held)
    if not suit:
        return ()
    if held["worn"]:
        if different_totals(suits):
            return ("take_off", "wear_best" if add else "wear_add")
        return ("take_off",)
    if held["code"] not in suits and suit["soak"] and soak(suits, add):
        return ("wear_add", "wear_best")
    return ("wear",)


def preview(row, held, items, suits, base, kind):
    from eotebot.sheet import label
    before = totals_shown(row, suits, base)
    add = int(kind == "wear_add") if kind in ("wear_add", "wear_best") else row["armour_add"]
    if kind in ("take_off", "remove"):
        suits = worn(r for r in items.values() if r["gear_id"] != held["gear_id"])
    else:
        suits = {**suits, held["code"]: armour(held)}
    after = totals_shown(row, suits, base, add)
    if kind == "take_off" or not held["worn"]:
        before["worn"], after["worn"] = held["worn"], 1-held["worn"]
    title = escape_typed(held["name"])
    if kind != "remove":
        title = render("gear_" + kind) + " · " + title
    return title + "\n" + changes(before, after, label), add


def inventory(row, items, suits, base):
    book = content().gear
    for i, r in items.items():
        name = escape_typed(r["name"])
        line = render("gear_row", item=name, count=r["quantity"], weight=weight(r, book),
                      worn=render("gear_worn") if r["worn"] else "", paid=r["paid"], increase=r["increase"])
        choice = None
        actions = tuple((k, render("gear_" + k)) for k in options(r, suits, row["armour_add"]))
        if not r["worn"] and len(actions) == 2:
            text = [render("gear_layers", item=name)]
            after = {**suits, r["code"]: armour(r)}
            old = totals_shown(row, suits, base)["soak"]
            for key, title in actions:
                new = totals_shown(row, after, base, key == "wear_add")["soak"]
                text.append(f"{title} · {old} → {new}")
            choice = c.RowChoice(render("gear_wear"), "\n".join(text), actions)
            actions = ()
        if (item := armour(r)) and item.get("notice"):
            line += "\n" + render("gear_" + item["notice"])
        yield c.Row(i, name, line, actions=actions, choice=choice)


def sections(tx, row, lines, numbers, items, suits):
    book = content().gear
    if not book:
        return
    n = row["character_id"]
    score = numbers.get(book["stat"])
    base = numbers.get(content().soak)
    load, limit, excess = carried(tx, n, score or 0, items.values())
    notes = [render("gear_total", load=load, limit=limit) if score else render("gear_stat", load=load)]
    if score and excess:
        names = ", ".join(content().characteristics[k] for k in book["affected"])
        notes.append(render("gear_over", n=excess, stats=names))
        if excess >= score:
            notes.append(render("gear_move"))
    if suits:
        notes.append(render("gear_breakdown", stat=content().characteristics[content().soak], base=base or "—",
                            armour=soak(suits, row["armour_add"]), other=row["soak_extra"],
                            soak=totals_shown(row, suits, base)["soak"]))
        if different_totals(suits):
            notes.append(render("gear_ruling", best=totals_shown(row, suits, base, False)["soak"],
                                add=totals_shown(row, suits, base, True)["soak"]))
    lines.extend(notes)
    rows = tuple(inventory(row, items, suits, base))
    title = render("gear_title")
    yield c.Section("gear", title, rows, form="gear", add=render("gear_add"), remove=render("gear_remove"),
                    pick="gear" if book["items"] else "", pick_label=render("gear_list"), heading=title,
                    intro="\n".join((render("gear_protection"), render("gear_manual"), render("fight_attach"))),
                    footer="\n".join(notes), empty=render("gear_empty"))


def describe(item):
    line = render("gear_price", weight=item["encumbrance"], price=item["price"], increase=item["increase"])
    if item["kind"] == "armour":
        line += render("gear_armour", soak=item["soak"], defence=item["defence"])
    return line


def list_note(credits):
    if credits is not None:
        return render("build_list_note", credits=credits)
    return render("gear_manual")


def picks(credits=None):
    items = (content().gear or {}).get("items", {})
    return c.Picks(tuple(c.Entry(k, v["label"], describe(v)) for k, v in items.items()),
                   title=render("gear_list"), note=list_note(credits))


def card(entry, guided=False):
    item = (content().gear or {}).get("items", {}).get(entry)
    if item:
        return offer(item, describe(item), guided)


def offer(item, description, guided):
    fields = [render("gear_" + key, n=item[key]) for key in ("page", "rarity", "hp") if key in item]
    if item.get("restricted"):
        fields.append(render("gear_restricted"))
    notes = table_notes(
        (item.get("kind") == "armour", "gear_wear_hint"),
        (item.get("kind") == "item" and not item["increase"], "gear_effect"),
        (item.get("notice"), "gear_" + item.get("notice", "")),
        *((True, "fight_row_" + k) for k in item.get("notices", ())),
        (item.get("stun_setting"), "fight_stun_pair"),
        (item.get("stun_half"), "fight_stun_only",
         dict(path=render("form_adjust_credits" if guided else "fight_credit_path"))))
    return c.Card(("**" + item["label"] + "**", description, *([" · ".join(fields)] if fields else []), *notes,
                   render("build_gear_free" if guided else "gear_manual")),
                  (("pay", render("gear_pay")), ("take", render("gear_free"))), commit=("pay", "take"))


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
    if not name.strip():
        return refuse("gear_required", box=render("field_gear_name"))
    del data["gear_name"]
    for key in FIELDS:
        if key == "gear_name":
            continue
        v = data.get(key, "")
        if (not v.isascii() or not v.isdecimal() or key == "quantity" and not int(v)
                or key == "worn" and v not in ("0", "1")):
            rule = render("gear_min") if key == "quantity" else render("gear_flag") if key == "worn" else ""
            return refuse("gear_number", box=render("field_" + key), rule=rule)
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
        lines.extend(charge(tx, n, price))
    lines.extend(Line(k, inputs(old)[k] if old else None, v, row=number) for k, v in inputs(item).items())
    c.revise(tx, n)
    call.journal.event("gear", n, lines=tuple(lines))
    return sheet_done(n)


def charge(tx, n, price):
    if price:
        balance, = tx.execute("SELECT credits FROM eote_sheets WHERE character_id=?", (n,)).fetchone()
        tx.execute("UPDATE eote_sheets SET credits=credits-? WHERE character_id=?", (price, n))
        yield Line("credits", balance, balance-price)


def change(call, change):
    from eotebot import sheet
    from engine.table.records import Need, Outcome
    tx, n = call.tx, call.character
    row = sheet.sheet(tx, n)
    book = content().gear
    if not book or row["variant"] != "eote":
        return refuse("gear_missing")
    if change.kind in (*WEAR, "remove"):
        number = change.data.get("row")
        items = sheet_rows.rows(tx, n, "gear")
        old = items.get(number)
        if not old:
            return refuse("gear_gone")
        remove = change.kind == "remove"
        text = render("gear_drop", name=escape_typed(old["name"]), quantity=old["quantity"]) if remove else ""
        suits = worn(items.values())
        add = row["armour_add"]
        if not remove and change.kind not in options(old, suits, add):
            return refuse("gear_gone")
        if not remove or old["worn"] and armour(old):
            detail, add = preview(row, old, items, suits, sheet.scores(tx, n).get(content().soak), change.kind)
            text = "\n".join(filter(None, (text, detail)))
        if not call.confirmed:
            shown = {"revision": row["revision"], "book": book["digest"], "add": add}
            return Outcome("needs", need=Need(("gear",), text, shown))
        lines = []
        if add != row["armour_add"]:
            tx.execute("UPDATE eote_sheets SET armour_add=? WHERE character_id=?", (add, n))
            lines.append(Line("armour_add", row["armour_add"], add))
        if remove:
            tx.execute("DELETE FROM eote_gear WHERE gear_id=?", (number,))
            lines.append(Line("gear_name", old["name"], None, row=number))
        elif not old["worn"] or change.kind == "take_off":
            tx.execute("UPDATE eote_gear SET worn=? WHERE gear_id=?", (1-old["worn"], number))
            lines.append(Line("worn", str(old["worn"]), str(1-old["worn"]), row=number))
        c.revise(tx, n)
        call.journal.event("gear", n, lines=tuple(lines))
        return sheet_done(n)
    return purchase(call, change, row, book["items"], book["digest"])


def purchase(call, change, row, items, digest, *, weapon=False):
    from engine.table.records import Need, Outcome
    code = change.data.get("entry")
    if change.kind not in ("pay", "take") or code not in items:
        return refuse("gear_gone")
    item = items[code]
    price = item["price"] if change.kind == "pay" else 0
    if price > row["credits"]:
        return refuse("gear_short", price=price, have=row["credits"])
    if not call.confirmed:
        guided = (foundation.draft(call.tx, call.character) or {}).get("applied")
        text = render("gear_ask", item=item["label"], price=price, left=row["credits"]-price)
        if guided and change.kind == "take":
            text += "\n" + render("build_cost_edit")
        for note in table_notes((not row["finished"] and item.get("restricted"), "build_restricted"),
                                (item.get("kind") == "armour", "gear_wear_hint"),
                                (item.get("stun_setting"), "fight_stun_pair")):
            text += "\n" + note
        return Outcome("needs", need=Need(("gear",), text, {"book": digest, "revision": row["revision"]}))
    if weapon:
        from eotebot import weapons
        return weapons.save(call, weapons.listed(item), price=price, companion=weapons.stun_profile(item))
    return save(call, dict(name=item["label"], encumbrance=item["encumbrance"], quantity=1, worn=0,
                           increase=item["increase"]), code=code, price=price)
