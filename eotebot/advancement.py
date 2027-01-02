"""Purchases and signed awards. Core pp. 30, 35, 43, 92–93, 128, 300–301."""
from dataclasses import replace

from engine.table import audience, authority, campaign_actions, contracts as c, pings, signed
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed
from eotebot import foundation, sheet, sheet_rows, trees
from eotebot.trees import names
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
    greyed = ("raise_stat",) if finished else ()
    state = model(tx, row) if content().trees else None
    if state:
        buttons += (("mark", render("tree_mark")),)
        eligible = state.skills()
        if not missing(tx, row["character_id"], eligible):
            greyed += ("mark",)
            info.append(render("tree_complete" if eligible else "tree_missing"))
    yield c.Section("advancement", title, (), heading=title, intro="\n".join(info), links=tuple(links),
                    buttons=buttons, greyed=greyed)
    if state:
        yield from state.sections()
        return
    rows, ranks = [], {}
    for number, item in sheet_rows.rows(tx, row["character_id"], "talents").items():
        key = item["name"].casefold()
        ranks[key] = ranks.get(key, 0) + int(item["paid"] > 0 or item["granted"])
        name = escape_typed(item["name"])
        line = render("advance_row", name=name, tree=escape_typed(item["tree"]), tier=item["tier"],
                      rank=max(1, ranks[key]), paid=item["paid"])
        if item["granted"]:
            line += " · " + render("build_granted")
        rows.append(c.Row(number, name, line, brief=item["tree"]))
    title = render("advance_talents")
    yield c.Section("talents", title, tuple(rows), heading=title, intro=render("advance_links"),
                    empty=render("advance_empty"), remove=render("advance_remove"))


def raise_price(book, score):
    return book["characteristic"] * (score + 1)


def training(book, rank, career):
    return book["skill"] * (rank + 1) + (0 if career else book["extra"])


def model(tx, row):
    return trees.Sheet(content(), row, sheet_rows.rows(tx, row["character_id"], "talents"))


def missing(tx, n, codes):
    trained = sheet.skills(tx, n)
    return [key for key in codes if not trained.get(key, {}).get("career_skill")]


def skill_names(codes):
    return ", ".join(content().skills[k]["label"] for k in codes)


def mark(tx, n, codes):
    taken = sheet.skills(tx, n)
    for code in codes:
        if code in taken:
            number = taken[code]["skill_id"]
            tx.execute("UPDATE eote_skills SET career_skill=1 WHERE skill_id=?", (number,))
        else:
            number = tx.execute("INSERT INTO eote_skills(character_id,code,career_skill) VALUES(?,?,1)",
                                (n, code)).lastrowid
            yield Line("skill", None, code, row=number)
        yield Line("career_skill", 0 if code in taken else None, 1, row=number)


def stamps(book):
    return {"book": book.advancement["digest"], "trees": book.trees["digest"]} if book.trees else {}


def preview(row, text):
    data = content()
    shown = {"book": (data.advancement or {}).get("digest"), "revision": row["revision"], **stamps(data)}
    return Outcome("needs", need=Need(("advance",), text, shown))


def remove(call, row, number):
    tx, n = call.tx, call.character
    entries = sheet_rows.rows(tx, n, "talents")
    old = entries.get(number)
    if not old:
        return refuse("advance_box")
    if not call.confirmed:
        where = render("tree_row", tier=old["tier"])
        lost = []
        if content().trees:
            before = trees.Sheet(content(), row, entries)
            if number in before.boxes:
                where = trees.position(before.boxes[number])
            after = trees.Sheet(content(), row, {k: v for k, v in entries.items() if k != number})
            for key, drawing in after.drawings.items():
                for box in sorted(drawing.orphans & before.drawings[key].path):
                    lost.append(f'{drawing.tree["label"]} · {after.box_label(key, box)}')
        question = render("tree_remove", name=escape_typed(old["name"]), tree=escape_typed(old["tree"]),
                          position=where)
        if lost:
            question += "\n" + "\n".join([render("tree_lost"), *lost])
        return preview(row, question)
    tx.execute("DELETE FROM eote_talents WHERE talent_id=?", (number,))
    c.revise(tx, n)
    call.journal.event("advance", n, lines=(Line("talent", old["name"], None, row=number),))
    return sheet_done(n)


def rank_step(state, code, price):
    if state.talents[code]["ranked"]:
        rank = state.ranks[code]
        return render("tree_rank_step", before=rank, after=rank+1)
    return render("tree_single" if price else "tree_free")


def tree_redraw(state, key, revision):
    target = next((i for i, (_, spec) in enumerate(state.listed, 1) if spec == key), 0)
    return (f"row:{target}", f"revision:{revision}")


def box_terms(state, data, placing):
    key, box, number = data.get("spec"), data.get("box"), data.get("row")
    if not placing and key in state.specs and key not in state.drawings:
        return refuse("tree_removed")
    if key not in state.drawings or type(box) != int or not 1 <= box <= 20:
        return refuse("advance_box")
    drawing = state.drawings[key]
    title = state.box_label(key, box)
    if box in drawing.held:
        return refuse("tree_already", box=title)
    code = drawing.codes[box]
    label = f'{drawing.tree["label"]} · {title}'
    if placing:
        if state.sources.get(number) != key or box not in state.choices(number):
            return refuse("tree_no_place")
        compare = render("tree_compare", paid=state.entries[number]["paid"],
                         price=state.prices["talents"][str(trees.tier(box))])
        return 0, "\n".join((label, compare, render("tree_settle")))
    if box not in drawing.open:
        links = ", ".join(state.box_label(key, b) for b in sorted(drawing.graph[box]))
        return replace(refuse("tree_blocked", box=title, links=links),
                       redraw=tree_redraw(state, key, state.row["revision"]))
    price = state.price(code, trees.tier(box))
    return price, label + "\n" + rank_step(state, code, price)


def write_box(tx, n, state, data, price, placing):
    key, box = data["spec"], data["box"]
    code, tier = state.drawings[key].codes[box], trees.tier(box)
    if placing:
        number = data["row"]
        old = state.entries[number]
        tx.execute("UPDATE eote_talents SET code=?,spec=?,box=?,tier=? WHERE character_id=? AND talent_id=?",
                   (code, key, box, tier, n, number))
    else:
        name = state.talents[code]["label"]
        tree = next(label for label, spec in state.listed if spec == key)
        number = tx.execute("INSERT INTO eote_talents(character_id,name,tree,tier,paid,code,spec,box) "
                            "VALUES(?,?,?,?,?,?,?,?)", (n, name, tree, tier, price, code, key, box)).lastrowid
        old = {}
        yield Line("talent", None, name, row=number)
    for field, value in (("code", code), ("spec", key), ("box", box), ("tier", tier)):
        if old.get(field) != value:
            yield Line("talent_" + field, old.get(field), value, row=number)


def special_terms(tx, row, data, state):
    listed, key = names(row), data.get("spec")
    if not listed:
        return refuse("advance_first")
    if key is not None and ("name" in data or "career" in data):
        return refuse("tree_use_list")
    if key is not None:
        if not state or key not in state.specs:
            return refuse("tree_changed")
        name = state.specs[key]["label"]
    else:
        name = data["name"]
        if not name or "," in name or data["career"] not in ("0", "1"):
            return refuse("advance_name")
    if name.casefold() in {s.casefold() for s in listed}:
        return refuse("advance_duplicate")
    combined = ", ".join((*listed, name))
    if len(combined) > sheet.TEXT["specialisations"]:
        return refuse("advance_long")
    count = len(listed) + 1
    if key is None:
        if state and trees.lookup(state.specs, name):
            return refuse("tree_use_list")
        book = content().advancement
        price = book["specialisation"] * count + (book["outside"] if data["career"] == "0" else 0)
        rate = render("advance_inside" if data["career"] == "1" else "advance_outside")
        label = render("advance_add", name=escape_typed(name), count=count, rate=rate)
        return price, label, combined, []
    price, note = state.specialisation(key)
    skills = state.specs[key]["skills"]
    added = missing(tx, row["character_id"], skills)
    summary = ", ".join(render("tree_new", name=skill_names([k])) if k in added else skill_names([k]) for k in skills)
    lines = [render("tree_add", name=name, count=count, note=render(note)), render("tree_bonus", skills=summary)]
    if not state.career:
        lines.append(render("tree_correct", careers=", ".join(r["label"] for r in state.careers.values())))
    return price, "\n".join(lines), combined, added


def talent_terms(tx, row, data):
    book = content().advancement
    if not book:
        return refuse("advance_missing")
    tree = {s.casefold(): s for s in names(row)}.get(data["tree"].casefold())
    name, tier = data["name"], data["tier"]
    if content().trees and trees.lookup(content().trees["specialisations"], data["tree"]):
        if not tree and foundation.draft(tx, row["character_id"]) is not None:
            return refuse("build_tree_missing")
        return refuse("tree_installed" if tree else "tree_not_listed")
    if not tree and "section" in data:
        return refuse("tree_removed")
    if not tree or not name or tier not in book["talents"]:
        return refuse("advance_box")
    owned = [item for item in sheet_rows.rows(tx, row["character_id"], "talents").values()
             if item["name"].casefold() == name.casefold()]
    price = book["talents"][tier]
    free = bool(owned) and all(item["tree"].casefold() != tree.casefold() for item in owned)
    label = render("advance_box_label", name=escape_typed(name), tree=escape_typed(tree), tier=tier)
    if content().trees:
        state = model(tx, row)
        if code := trees.lookup(state.talents, name):
            price = state.price(code, int(tier))
            label += "\n" + rank_step(state, code, price)
            free = False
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
        return remove(call, row, number)
    if "trees" in data and (not content().trees or any(data.get(k) != v for k, v in stamps(content()).items())):
        return refuse("tree_changed")
    book = content().advancement
    if not book:
        return refuse("advance_missing")
    state = model(tx, row) if content().trees and kind in ("box", "place", "specialise", "mark") else None
    if kind in ("box", "place", "mark") and not state:
        return refuse("tree_changed")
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
        price = raise_price(book, current)
    elif kind == "specialise":
        terms = special_terms(tx, row, data, state)
        if isinstance(terms, Outcome):
            return terms
        price, label, combined, added = terms
    elif kind == "mark":
        eligible = state.skills()
        added = missing(tx, n, eligible)
        if not added:
            return refuse("tree_complete" if eligible else "tree_missing")
        price, label = 0, render("tree_repair", skills=skill_names(added))
    elif kind in ("box", "place"):
        terms = box_terms(state, data, kind == "place")
        if isinstance(terms, Outcome):
            return terms
        price, label = terms
    elif kind == "talent":
        terms = talent_terms(tx, row, data)
        if isinstance(terms, Outcome):
            return terms
        price, label, free = terms
        label += "\n" + render("tree_manual" if content().trees else "advance_links")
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
    if kind in ("specialise", "mark") and added and not row["finished"]:
        # A draft can also be a copy or have typed corrections. Check the actual
        # ranks about to change status without assuming how they were acquired.
        taken = sheet.skills(tx, n)
        converted = [code for code in added if code in taken and taken[code]["rank"]]
        if converted:
            label += "\n" + render("build_conversion", skills=skill_names(converted))
    balance = row["experience"]
    if price > balance:
        return refuse("advance_short", need=price, have=balance)
    # Two competing Confirm buttons share the same sheet revision and price table.
    if kind == "talent" and free:
        if data.get("book") != book["digest"] or data.get("revision_stamp") != row["revision"]:
            return refuse("advance_stale")
    elif not call.confirmed:
        return preview(row, label if kind in ("place", "mark") else quote(row, label, price))
    lines = []
    if kind == "train":
        tx.execute("UPDATE eote_skills SET rank=rank+1 WHERE skill_id=?", (number,))
        lines.append(Line("rank", current, current+1, row=number))
    elif kind == "raise_stat":
        save_scores(tx, n, {code: current+1})
        lines.append(Line("score:" + code, current, current+1))
    elif kind == "specialise":
        tx.execute("UPDATE eote_sheets SET specialisations=? WHERE character_id=?", (combined, n))
        lines.append(Line("specialisations", row["specialisations"], combined))
    elif kind in ("box", "place"):
        lines.extend(write_box(tx, n, state, data, price, kind == "place"))
    elif kind == "talent":
        number = tx.execute("INSERT INTO eote_talents(character_id,name,tree,tier,paid) VALUES(?,?,?,?,?)",
                            (n, data["name"], data["tree"], int(data["tier"]), price)).lastrowid
        lines.append(Line("talent", None, data["name"], row=number))
    if kind in ("specialise", "mark"):
        lines.extend(mark(tx, n, added))
    if kind not in ("mark", "place"):
        tx.execute("UPDATE eote_sheets SET experience=? WHERE character_id=?", (balance-price, n))
        lines.append(Line("experience", balance, balance-price))
    c.revise(tx, n)
    call.journal.event("advance", n, lines=tuple(lines))
    if kind == "mark" or kind == "specialise" and "spec" in data:
        if not added:
            return Outcome("done", detail=Msg("tree_bonus_marked", name=state.specs[data["spec"]]["label"]))
        return Outcome("done", detail=Msg("tree_marked", skills=skill_names(added)))
    if kind in ("box", "talent") and content().trees:
        # Details can reorder the trees between the original quote and a new confirmation.
        if kind == "box":
            return Outcome("done", redraw=tree_redraw(state, data["spec"], row["revision"] + 1))
        target = next((i for i, name in enumerate(names(row), 1) if name.casefold() == data["tree"].casefold()), 0)
        return Outcome("done", redraw=(f'row:{target}', f'revision:{row["revision"] + 1}'))
    if kind == "raise_stat":
        return Outcome("done", detail=Msg("advance_raised"))
    if kind == "specialise":
        return Outcome("done", detail=Msg("advance_mark"))
    return sheet_done(n)
