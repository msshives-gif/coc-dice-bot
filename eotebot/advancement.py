"""Purchases and signed awards. Core pp. 30, 35, 43, 92–93, 128, 300–301."""
from dataclasses import replace

from engine.table import audience, authority, campaign_actions, contracts as c, pings, signed
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed
from eotebot import sheet, sheet_rows
from eotebot.content import content


def participants(tx, cid, n):
    from eotebot.campaigns import Roster
    return [p for p in Roster(tx).active_participants(cid) if n is None or p.character_id == n]


def scope(tx, request):
    base = campaign_actions.linked_scope(tx, request, place="dest_link")
    people = participants(tx, request.campaign, request.action.character)
    if not people:
        raise authority.Cancel(refuse("award_empty"))
    return replace(base, required=tuple(c.EventPermit("award", p.character_id) for p in people))


def award(call, data):
    from eotebot.campaigns import Roster
    from eotebot.destiny import valid_reason
    tx, cid = call.tx, call.campaign
    amount, reason = data["amount"], data["reason"]
    if type(amount) != int or not 1 <= amount <= sheet.LIMIT or not valid_reason(reason):
        return refuse("award_invalid")
    rows, terms = {}, []
    for person in participants(tx, cid, call.character):
        n = person.character_id
        row = sheet.sheet(tx, n)
        if row["variant"] != "eote" or row["owner"] != person.user_id or not row["finished"]:
            return refuse("cast_target")
        if max(row["earned"], row["experience"]) + amount > sheet.LIMIT:
            return refuse("award_limit")
        terms.append((row["revision"], Roster(tx).membership_revision(cid, person.user_id)))
        notice = render("award_line", owner=person.user_id, name=escape_typed(row["name"]), n=n, amount=amount,
                        reason=escape_typed(reason))
        rows[n] = row, notice
    if not rows:
        return refuse("award_empty")
    if not call.confirmed:
        text = "\n".join(note for _, note in rows.values())
        return Outcome("needs", need=Need(("award",), text, {"roster": str(terms)}))
    for n, (row, note) in rows.items():
        tx.execute("UPDATE eote_sheets SET earned=earned+?,experience=experience+? WHERE character_id=?",
                   (amount, amount, n))
        c.revise(tx, n)
        lines = tuple(Line(k, row[k], row[k]+amount) for k in ("earned", "experience"))
        call.journal.event("award", n, lines=(*lines, signed.notice(note)))
    return signed.delivered(call, pings.recipients(call.actor, tx=tx, changed=tuple(rows)))


def sections(tx, row):
    title = render("advance_title")
    info = [render("advance_totals", **{k: row[k] for k in sheet.FUNDS}), render("advance_check")]
    finished = row["finished"]
    if finished:
        info.append(render("advance_finished"))
    if not content().advancement:
        info.append(render("advance_missing"))
    buttons = (("raise_stat", render("advance_raise")),) if finished else ()
    links = [] if finished else [("raise_stat", render("advance_raise"), False)]
    links.extend((key, render("advance_" + key), False) for key in ("specialise", "talent"))
    yield c.Section("advancement", title, (), heading=title, intro="\n".join(info), links=tuple(links),
                    buttons=buttons, greyed=("raise_stat",) if finished else ())
    rows, ranks = [], {}
    for number, item in sheet_rows.rows(tx, row["character_id"], "talents").items():
        key = item["name"].casefold()
        ranks[key] = ranks.get(key, 0) + int(item["paid"] > 0)
        name = escape_typed(item["name"])
        line = render("advance_row", name=name, tree=escape_typed(item["tree"]), tier=item["tier"],
                      rank=max(1, ranks[key]), paid=item["paid"])
        rows.append(c.Row(number, name, line))
    title = render("advance_talents")
    yield c.Section("talents", title, tuple(rows), heading=title, intro=render("advance_links"),
                    empty=render("advance_empty"), remove=render("advance_remove"))


def training(book, rank, career):
    return book["skill"] * (rank + 1) + (0 if career else book["extra"])


def names(row):
    return [s.strip() for s in row["specialisations"].split(",") if s.strip()]


def talent_terms(tx, row, data):
    # Owner question 2. The player identifies the box and checks the path on their own tree.
    book = content().advancement
    if not book:
        return refuse("advance_missing")
    trees = {s.casefold(): s for s in names(row)}
    tree = trees.get(data["tree"].casefold())
    name, tier = data["name"], data["tier"]
    if not tree or not name or tier not in book["talents"]:
        return refuse("advance_box")
    owned = [item for item in sheet_rows.rows(tx, row["character_id"], "talents").values()
             if item["name"].casefold() == name.casefold()]
    price = book["talents"][tier]
    free = bool(owned) and all(item["tree"].casefold() != tree.casefold() for item in owned)
    label = render("advance_box_label", name=escape_typed(name), tree=escape_typed(tree), tier=tier)
    return price, label, free


def quote(row, label, price):
    return "\n".join((label, render("advance_price", price=price, before=row["experience"],
                                    after=row["experience"]-price), render("advance_check")))


def change(call, change):
    from eotebot.changes import save_scores
    tx, n, data, kind = call.tx, call.character, change.data, change.kind
    row = sheet.sheet(tx, n)
    if row["variant"] != "eote":
        return refuse("sheet_owner")
    number = data.get("row")
    if kind == "remove" and data.get("section") == "talents":
        old = sheet_rows.rows(tx, n, "talents").get(number)
        if not old:
            return refuse("advance_box")
        tx.execute("DELETE FROM eote_talents WHERE talent_id=?", (number,))
        c.revise(tx, n)
        call.journal.event("advance", n, lines=(Line("talent", old["name"], None, row=number),))
        return sheet_done(n)
    book = content().advancement
    if not book:
        return refuse("advance_missing")
    if kind == "train":
        skill = next((s for s in sheet.skills(tx, n).values() if s["skill_id"] == number), None)
        if not skill:
            return refuse("sheet_select")
        current = skill["rank"]
        cap = 5 if row["finished"] else book["skill_cap"]
        price = training(book, current, skill["career_skill"])
        label = sheet.skill_line(skill)
    elif kind == "raise_stat":
        if row["finished"]:
            return refuse("advance_finished")
        code = data.get("code")
        current = sheet.scores(tx, n).get(code)
        if not current:
            return refuse("advance_score")
        label, cap = content().characteristics[code], book["characteristic_cap"]
        price = book["characteristic"] * (current + 1)
    elif kind == "specialise":
        listed, name = names(row), data["name"]
        if not listed:
            return refuse("advance_first")
        if not name or "," in name or data["career"] not in ("0", "1"):
            return refuse("advance_name")
        if name.casefold() in {s.casefold() for s in listed}:
            return refuse("advance_duplicate")
        combined = ", ".join((*listed, name))
        if len(combined) > sheet.TEXT["specialisations"]:
            return refuse("advance_long")
        price = book["specialisation"] * (len(listed)+1) + (book["outside"] if data["career"] == "0" else 0)
        label = render("advance_add", name=escape_typed(name), count=len(listed)+1, flag=data["career"])
    elif kind == "talent":
        terms = talent_terms(tx, row, data)
        if isinstance(terms, Outcome):
            return terms
        price, label, free = terms
        label += "\n" + render("advance_links")
        if data.get("free"):
            if not free:
                return refuse("advance_box")
            price = 0
    else:
        return refuse("sheet_invalid")
    if kind in ("train", "raise_stat"):
        if current >= cap:
            return refuse("advance_cap", cap=cap)
        label = render("advance_step", name=label, old=current, new=current+1, cap=cap)
    balance = row["experience"]
    if price > balance:
        return refuse("advance_short", need=price, have=balance)
    # Two competing Confirm buttons share the same sheet revision and price table.
    if kind == "talent" and free:
        if data.get("book") != book["digest"] or data.get("revision_stamp") != row["revision"]:
            return refuse("advance_stale")
    elif not call.confirmed:
        return Outcome("needs", need=Need(("advance",), quote(row, label, price),
                                          {"book": book["digest"], "revision": row["revision"]}))
    if kind == "train":
        tx.execute("UPDATE eote_skills SET rank=rank+1 WHERE skill_id=?", (number,))
        line = Line("rank", current, current+1, row=number)
    elif kind == "raise_stat":
        save_scores(tx, n, {code: current+1})
        line = Line("score:" + code, current, current+1)
    elif kind == "specialise":
        tx.execute("UPDATE eote_sheets SET specialisations=? WHERE character_id=?", (combined, n))
        line = Line("specialisations", row["specialisations"], combined)
    else:
        number = tx.execute("INSERT INTO eote_talents(character_id,name,tree,tier,paid) VALUES(?,?,?,?,?)",
                            (n, data["name"], data["tree"], int(data["tier"]), price)).lastrowid
        line = Line("talent", None, data["name"], row=number)
    tx.execute("UPDATE eote_sheets SET experience=? WHERE character_id=?", (balance-price, n))
    c.revise(tx, n)
    call.journal.event("advance", n, lines=(line, Line("experience", balance, balance-price)))
    if kind == "raise_stat":
        return Outcome("done", detail=Msg("advance_raised"))
    if kind == "specialise":
        return Outcome("done", detail=Msg("advance_mark"))
    return sheet_done(n)
