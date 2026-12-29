"""Owner forms and GM quotes share one writer and journal format."""
from dataclasses import replace
import re

from engine.table.journal import Line
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown as escape
from imbot.content import content
from imbot.payments import revise
from imbot.standing import Book, FIELDS, Row
from imbot.standing_data import WIDTH, checked, clean, legacy


def refused(key, **params):
    return Outcome("refused", Msg("standing_" + key, **params))


def _number(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"[+-]?[0-9]{1,6}", value.strip()):
        return int(value)


def _save(call, before, after):
    tx, n = call.tx, call.character
    if not after:
        tx.execute("DELETE FROM im_standing WHERE character_id=? AND standing_id=?", (n, before.id))
        return Line("standing", before.text(), None, row=before.id)
    values = (after.faction, after.contact, after.rating, after.temporary, n)
    if before:
        tx.execute("UPDATE im_standing SET faction=?,contact=?,rating=?,temporary=? "
                   "WHERE character_id=? AND standing_id=?", (*values, before.id))
        return Line("standing", before.text(), after.text(), row=before.id)
    rid = tx.execute("INSERT INTO im_standing(faction,contact,rating,temporary,character_id) VALUES (?,?,?,?,?)",
                     values).lastrowid
    return Line("standing", None, after.text(), row=rid)


def describe(old, new):
    return render("standing_change", old=old or "—", new=new or "—")


def tell(lines):
    return [describe(line["old"], line["new"]) if line["key"] == "standing" else line["new"] for line in lines]


def _record(call, changes, *, mission="", skipped=()):
    lines = []
    if mission:
        lines.append(Line("mission", None, render("standing_review", mission=escape(mission))))
    for before, after in changes:
        lines.append(_save(call, before, after))
    if changes or not mission:
        checked(call.tx, call.character)
    if not mission and not changes:
        lines.append(Line("reminder", None, render("standing_checked")))
    lines.extend(Line("reminder", None, line) for line in skipped)
    book = Book(call.tx, call.character)
    if mission and changes:
        lines.append(Line("reminder", None, render("standing_later")))
    for k in dict.fromkeys(r.key[0] for pair in changes for r in pair if r):
        if not mission and k in book.names:
            lines.extend(Line("reminder", None, text) for text in book.reminders(k))
    if any(after and after.temporary for _, after in changes):
        lines.append(Line("reminder", None, render("standing_expiry")))
    if mission and not changes and not skipped:
        lines.append(Line("reminder", None, render("standing_none_due")))
    call.journal.event("standing_mission" if mission else "standing", call.character,
                       reason=mission, lines=tuple(lines))
    revise(call.tx, call.character)
    redraw = (f"sheet:{call.character}",)
    if not mission and changes and changes[0][1]:
        redraw += (f"row:{lines[0].row}",)
    return Outcome("done", redraw=redraw)


def edit(call, change, *, gm=False, unrated=False):
    scale = content().personal
    if not scale:
        return refused("off")
    if not call.tx.execute("SELECT 1 FROM characters WHERE character_id=? AND variant='im'",
                           (call.character,)).fetchone():
        return refused("character")
    book = Book(call.tx, call.character)
    data = change.data
    if change.kind == "standing_checked" or gm and data.get("checked"):
        if (not legacy(call.tx, call.character)[0] or change.fields
                or gm and any(data.get(k) is not None for k in ("faction", "contact", "rating", "temporary"))
                or data.get("remove")):
            return refused("no_check")
        if gm and not call.confirmed:
            return Outcome("needs", need=Need(("standing",), render("standing_dismiss"), {}))
        return _record(call, [])
    if gm:
        if not data.get("faction"):
            return refused("invalid")
        faction, contact = clean(data["faction"]), clean(data["contact"] or "")
        before = next((r for r in book.rows if r.key == (faction.casefold(), contact.casefold())), None)
        rating, temp, remove = data["rating"], data["temporary"], data["remove"]
        if temp is None:
            temp = before.temporary if before else 0
        if rating is None and before:
            rating = before.rating
    else:
        fields = change.fields
        remove = change.kind == "remove"
        if not remove and (not fields or len({e.row for e in fields}) != 1 or any(
                e.key not in FIELDS or e.op not in ("set", "clear") for e in fields)):
            return refused("invalid")
        rid = data.get("row") if remove else fields[0].row
        before = next((r for r in book.rows if r.id == rid), None)
        if rid is not None and not before:
            return refused("missing")
        original = before or Row(0, "", "", None, 0)
        values = dict(zip(FIELDS, (original.faction, original.contact, original.rating, original.temporary)))
        values.update({e.key: e.value if e.op == "set" else "" for e in fields})
        faction, contact, rating, temp = values.values()
        faction, contact = clean(faction), clean(contact)
        temp = temp or 0
    if remove:
        if not before:
            return refused("missing")
        after = None
    else:
        if not faction or any(s and (not s.isprintable() or len(s) > WIDTH) for s in (faction, contact)):
            return refused("invalid")
        rating, temp = _number(rating), _number(temp)
        bonus = 0 if contact else book.bonus.get(faction.casefold(), 0)
        # Imported names, like creation contacts, may still await an agreed rating.
        if not (unrated and contact and rating is None) and (
                rating is None or not scale["low"] <= rating + bonus <= scale["high"]):
            return refused("range", low=scale["low"], high=scale["high"])
        if temp is None or not 0 <= temp <= 999 or temp and not contact:
            return refused("temporary")
        after = Row(before.id if before else 0, faction, contact, rating, temp)
        if any(r != before and r.key == after.key for r in book.rows):
            return refused("duplicate")
        if (before and not before.contact and (after.contact or before.key[0] != after.key[0])
                and book.contacts.get(before.key[0])):
            return refused("move", faction=escape(before.faction))
    quote = describe(before.text() if before else None, after.text() if after else None)
    unusual = after and not contact and rating + book.bonus.get(after.key[0], 0) > scale["usual"]
    if unusual:
        quote += "\n" + render("standing_exception", faction=escape(faction), limit=scale["usual"])
    if not call.confirmed and (gm or remove or unusual):
        return Outcome("needs", need=Need(("standing",), quote, {}))
    return _record(call, [(before, after)])


def check_mission(call, label):
    scale = content().personal
    if not scale:
        return refused("off")
    if not label.strip() or len(label) > 80 or not label.isprintable():
        return refused("label")
    mission = clean(label)
    if any(clean(reason).casefold() == mission.casefold() for reason, in call.tx.execute(
            "SELECT reason FROM events WHERE campaign_id=? AND kind='standing_mission'", (call.campaign,))):
        return refused("repeat", mission=escape(mission))


def mission(call, label):
    """Core p. 194. One quoted drop per qualifying faction, after the campaign check."""
    scale = content().personal
    mission = clean(label)
    book = Book(call.tx, call.character)
    count, step = scale["contacts"], scale["step"]
    changes, skipped = [], []
    for k, name in book.names.items():
        negative = book.group(k, -1)
        if len(negative) < count:
            continue
        before = book.base.get(k)
        total = book.total(k) - step
        if total < scale["low"]:
            skipped.append(render("standing_floor", faction=escape(name)))
            continue
        rating = total - book.bonus.get(k, 0)
        changes.append((before, Row(before.id if before else 0, name, "", rating, 0)))
        changes.extend((r, replace(r, rating=r.rating + step)) for r in negative[:count])
    if not call.confirmed:
        lines = [render("standing_review", mission=escape(mission))]
        lines.extend(describe(old.text() if old else None, new.text()) for old, new in changes)
        lines.extend(skipped)
        if changes or not skipped:
            lines.append(render("standing_confirm" if changes else "standing_none_due"))
        return Outcome("needs", need=Need(("standing",), "\n".join(lines), {}))
    return _record(call, changes, mission=mission, skipped=skipped)
