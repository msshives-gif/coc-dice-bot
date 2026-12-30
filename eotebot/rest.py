"""Shared track arithmetic for first aid, sleep and end-of-encounter recovery."""
from engine.table import contracts as c
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome, Version
from engine.text.i18n import Msg, render
from eotebot import sheet, sheet_rows
from eotebot.content import content


BUTTONS = ("stim", "patch", "night", "day", "week")


def dose(row, book, key):
    if key == "patch":
        return book["patch"] if row["patches"] < book["limit"] else 0
    return max(0, book["first"] - row["stims"] * book["fall"])


def sections(tx, row):
    if row["variant"] == "minion" or not row["finished"]:
        return
    book = content().recovery
    injuries = sheet_rows.rows(tx, row["character_id"], "injuries")
    title = render("rest_title")
    intro = [render("rest_rules" if book else "recovery_missing")]
    disabled = []
    for key in ("stim", "patch"):
        amount = dose(row, book, key) if book else 0
        if not row["wounds"] or not amount:
            disabled.append(key)
        if book:
            intro.append(render("rest_dose" if amount else "rest_empty", item=render("rest_" + key), n=amount))
    if not row["wounds"]:
        intro.append(render("rest_unhurt"))
    if not row["stims"] and not row["patches"]:
        disabled.append("day")
        intro.append(render("rest_fresh"))
    rows = tuple(c.Row(i, item["label"], item["label"] + " · " + (item["severity"] or "—"),
                       greyed=() if item["severity"] else ("weekly",))
                 for i, item in injuries.items())
    links = (("weekly", render("rest_attempt"), True),) if rows else ()
    buttons = tuple((key, render("rest_" + key)) for key in BUTTONS)
    yield c.Section("recovery", title, rows, heading=title, buttons=buttons, links=links,
                    intro="\n".join(intro), empty=render("rest_none"), greyed=tuple(disabled))


def over(row):
    return row["wounds"] > row["wound_threshold"] or (
        row["strain_threshold"] is not None and row["strain"] > row["strain_threshold"])


def healed(row, wounds=0, strain=0, *, sleep=False, reset=False):
    after = dict(row, wounds=max(0, row["wounds"]-wounds), strain=0 if sleep else max(0, row["strain"]-strain))
    if reset or sleep:
        after.update(stims=0, patches=0)
    return after


def receipt(row, after):
    lines = [render("rest_healed", wounds=row["wounds"]-after["wounds"], strain=row["strain"]-after["strain"])]
    if over(row) and not over(after):
        if after["wounds"] == row["wound_threshold"]:
            lines.append(render("sheet_wound_equal"))
        else:
            lines.append(render("rest_awake"))
    else:
        lines.extend(sheet.warnings(after))
    return "\n".join(lines)


def save(call, before, after, *, sleep=False, removed=(), test=None, version=1):
    n = call.character
    lines = [Line(k, before[k], after[k]) for k in ("wounds", "strain", "stims", "patches")
             if before[k] != after[k]]
    for item in removed:
        i = item["injury_id"]
        if call.tx.execute("DELETE FROM eote_injuries WHERE injury_id=? AND character_id=?", (i, n)).rowcount != 1:
            raise ValueError("Missing injury")
        lines.append(Line("injury", item["label"], None, row=i))
    if sleep:
        call.tx.execute("UPDATE eote_recovery SET lapsed=1 WHERE character_id=? AND test_id IS NULL", (n,))
    call.tx.execute("UPDATE eote_sheets SET wounds=?, strain=?, stims=?, patches=? WHERE character_id=?",
                    (after["wounds"], after["strain"], after["stims"], after["patches"], n))
    c.revise(call.tx, n)
    call.journal.event("recovery", n, lines=tuple(lines or [Line("wounds", before["wounds"], after["wounds"])]),
                       reason=call.action.kind, reads=(Version("test", test, version),) if test else ())


def change(call, key):
    book = content().recovery
    if not book:
        return refuse("recovery_missing")
    row = sheet.sheet(call.tx, call.character)
    if not row["finished"] or row["variant"] == "minion":
        return refuse("rest_ineligible")
    sleep = key in ("night", "week")
    if key in ("stim", "patch"):
        amount = dose(row, book, key)
        if not amount or not row["wounds"]:
            return refuse("rest_no_dose")
        after = healed(row, wounds=amount)
        after["stims" if key == "stim" else "patches"] += 1
    else:
        if key == "day" and not (row["stims"] or row["patches"]):
            return refuse("rest_fresh")
        nights = {"day": 0, "night": 1, "week": 7}[key]
        after = healed(row, nights * book["night"], sleep=sleep, reset=True)
    text = Msg("rest_receipt", item=render("rest_" + key), result=receipt(row, after),
               note=render("rest_plain" if key == "week" else "rest_reset" if sleep or key == "day" else "rest_used",
                           stims=after["stims"], patches=after["patches"]))
    if not call.confirmed:
        return Outcome("needs", need=Need(("recovery",), text, dict(revision=row["revision"], recovery=book["digest"])))
    save(call, row, after, sleep=sleep)
    return Outcome("done", detail=text, redraw=(f"sheet:{call.character}",))
