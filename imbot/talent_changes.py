"""Talent writes under the journal lock, including the effects of taking and losing a row."""
import re
from dataclasses import replace

from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from imbot import (advancement, combatants, experience, gear_changes, payments, talent_purchases, talent_sheet,
                   talent_requests, talents, xp_sheet)
from imbot import corruption, corruption_changes
from imbot.content import content
from imbot.sheet import balance


def done(call, lines, row=None):
    payments.revise(call.tx, call.character)
    call.journal.event("talent", call.character, lines=tuple(lines))
    return Outcome("done", redraw=(f"sheet:{call.character}", *((f"row:{row}",) if row else ())))


def _pool(call, delta):
    """pp. 48, 88, 108, 220. At zero a spend and a burn can look the same."""
    old = balance(call.tx, call.character)
    preserve = delta > 0 and (old.now == 0 or old.now != old.total)
    now = old.now if preserve else max(0, old.now + delta)
    new = old.correct(max(0, old.total + delta), now, old.extra)
    payments.save(call.tx, call.character, new)
    lines = list(payments.lines(old, new))
    if preserve:
        key = "talent_pool_empty" if old.now == 0 else "talent_pool_spent"
        lines.append(Line("talent_warning", None, render(key)))
    elif old.now + delta < 0:
        warning = render("talent_pool_floor", total=max(0, -delta - old.total), available=-delta - old.now)
        lines.append(Line("talent_warning", None, warning))
    return lines


def _changed(call, before, after, lines, *, conversion=False):
    def total(held, key):
        return sum(talents.effects(row).get(key, 0) for row in held)
    corruption_changes.grants(call, before, after, lines, conversion=conversion)
    delta = total(after, "fate") - total(before, "fate")
    if delta and not conversion:
        lines.extend(_pool(call, delta))
    if total(after, "carry") != total(before, "carry"):
        lines.extend(gear_changes.settle(call))


def _insert(call, row, lines):
    fields = ",".join(talents.FIELDS)
    marks = ",".join("?" * (len(talents.FIELDS) + 1))
    number = call.tx.execute(f"INSERT INTO im_talents(character_id,{fields}) VALUES({marks})",
                             (call.character, *(row[k] for k in talents.FIELDS))).lastrowid
    row["talent_id"] = number
    lines.append(Line("talent_add", None, talents.label(row), row["source"], number))
    return number


def _draw(call, table):
    roll, = call.dice(1, 100)
    return roll, next(row for row in table if row["max"] >= roll)


def _random(call, sheet, parent, count, lines, creation_draw):
    """pp. 74, 112. Give clear grants immediately. The GM settles unavailable results."""
    data = content().talents
    pending = count
    for _ in range(100):  # even an endless stream of double draws must give control back
        if pending == 0:
            return
        roll, result = _draw(call, data.random)
        pending -= 1
        choices = result["choices"]
        if not choices:
            pending += 2
            yield f"{roll} → ×2"
            continue
        names = " / ".join(data.entries[k]["name"] for k in choices)
        key = choices[0]
        row = talents.prepare(sheet, key, source="random", creation_draw=creation_draw)
        if len(choices) > 1:
            answer = render("talent_decide")
        elif any(r["entry"] == key for r in sheet.held):
            answer = render("talent_replace")
        elif (isinstance(row, str) or (sheet.warnings(row) and not talents.effects(row).get("random_exception"))
              or talents.effects(row).get("fate", 0) + balance(call.tx, call.character).total >= 2**63):
            answer = render("talent_decide")
        else:
            row["parent_id"] = parent
            _insert(call, row, lines)
            sheet.held.append(row)
            answer = " ".join([render("talent_granted"), *sheet.warnings(row)])
        yield f"{roll} → {names} · {answer}"
    if pending:
        yield render("talent_remaining", count=pending)


def _gain(call, sheet, row, lines, record_draws=None):
    number = _insert(call, row, lines)
    effect = talents.effects(row)
    drawn = []
    if "draw" in effect:
        drawn.extend(_random(call, sheet, number, effect["draw"], lines, row["source"] in talents.CREATION))
    if effect.get("mutate"):  # guide p. 66
        held = corruption.read(call.tx, call.character)
        saved = held.takings.get("pair:"+corruption.taking(row))
        if saved:
            drawn.extend(saved["rolled"].splitlines())
        known = {corruption.canonical(r[2]) for r in held.all_entries()}
        for sign in (() if saved else ("positive", "negative")):
            for _ in range(50):
                die, result = _draw(call, content().talents.mutations)
                name = corruption.canonical(result[sign])
                if name not in known:
                    known.add(name)
                    note = result.get(sign + "_note", "")
                    drawn.append(f"{die} → {result[sign]}" + (" · " + note if note else ""))
                    break
                drawn.append(render("corr_reroll", roll=die, name=result[sign]))
                if all(corruption.canonical(r[sign]) in known for r in content().talents.mutations):
                    drawn.append(render("corr_exhausted"))
                    break
            else:
                drawn.append(render("corr_exhausted"))
    if drawn:
        row["rolled"] = "\n".join(drawn)
        call.tx.execute("UPDATE im_talents SET rolled=? WHERE talent_id=?", (row["rolled"], number))
        if record_draws:
            record_draws(drawn)
        else:
            for text in drawn:
                key = "talent_pair" if effect.get("mutate") else "talent_draw"
                lines.append(Line(key, None, text, talents.label(row), number))
    for note in talents.taking_notes(sheet, row, effect, receipt=True):
        lines.append(Line("talent_warning", None, note, row=number))
    for warning in sheet.warnings(row):
        lines.append(Line("talent_warning", None, warning, row=number))


def take(call, entry, *, option="", subject="", source="play", count=1, legacy=None, approved=False,
         manual=False, creation_draw=False, record_draws=None, event=True, existing=False):
    """The Add and purchase seam. Stable catalogue id, one or more takings, inside the caller's
    transaction. Refusals write nothing. On success the caller can charge in this same request.
    Use source="xp" with approved=True for a GM-approved purchase. Only the form sets manual.
    A legacy number selects an existing grant to record without its acquisition effects.
    With event=False the lines are returned for the caller's own event (an XP purchase), not journalled here."""
    if combatants.card(call.tx, call.character) or type(count) is not int or not 1 <= count <= talents.LIMIT:
        return refuse("talent_count")
    converting = existing or legacy is not None
    if converting and count != 1:
        return refuse("talent_count")
    sheet = talents.Sheet.read(call.tx, call.character)
    before = list(sheet.held)
    proposed = []
    for _ in range(count):
        row = talents.prepare(sheet, entry, option, subject, source, approved=approved, creation_draw=creation_draw)
        if isinstance(row, str):
            return refuse(row)
        proposed.append(row)
        sheet.held.append(row)
    if why := corruption.talent_busy(call.tx, call.character, proposed, drawing=not converting):
        return Outcome("refused", why)
    grant = sum(talents.effects(r).get("fate", 0) for r in proposed)
    if not converting and grant and balance(call.tx, call.character).total + grant >= 2**63:
        return refuse("talent_fate_limit")
    lines = []
    if legacy is not None:
        original, = call.tx.execute("SELECT talents FROM im_sheets WHERE character_id=?", (call.character,)).fetchone()
        spans = list(talents.legacy_spans(original))
        if not 1 <= legacy <= len(spans):
            return refuse("talent_legacy_missing")
        start, end = spans[legacy - 1]
        if end < len(original):
            end += 1
        elif start:
            start -= 1
        kept = original[:start] + original[end:]
        call.tx.execute("UPDATE im_sheets SET talents=? WHERE character_id=?", (kept, call.character))
        lines.append(Line("talents", original, kept))
    if converting:
        number = _insert(call, proposed[0], lines)
        lines.append(Line("talent_warning", None, render("talent_recorded"), row=number))
    else:
        for row in proposed:
            _gain(call, sheet, row, lines, record_draws)
    if manual and source == "xp":
        lines.append(Line("talent_warning", None, render("talent_no_xp")))
    _changed(call, before, sheet.held, lines, conversion=converting)
    if not event:
        return lines
    result = done(call, lines, proposed[-1]["talent_id"])
    return close_taken(call, result, lines)


def close_taken(call, result, lines):
    rows = [line.row for line in lines if line.key == "talent_add"]
    if rows and (cid := talent_requests.campaign(call.tx, call.character)):
        entries = {r["entry"] for r in talents.rows(call.tx, call.character) if r["talent_id"] in rows}
        announcements = talent_requests.cancel(call.tx, cid, call.character, call.actor, taken=entries,
                                               channel=call.channel)
        if announcements:
            return replace(result, announcements=announcements)
    return result


def give_back(call, entry):
    """Undo the XP purchase of log entry `entry`: the taking its own event added and the talents that taking
    granted, with their effects, as Remove does. Returns the lines for the refund's event, or a refusal, checked again
    under the lock (imbot/talent_purchases.py::blocked). Writes nothing on a refusal."""
    if why := talent_purchases.blocked(call.tx, call.character, entry):
        return Outcome("refused", why)
    row, _ = talent_purchases.takings(call.tx, call.character)[entry]
    held = talents.rows(call.tx, call.character)
    if not talents.removable(held, row):
        return refuse("xp_unavailable")
    removed = talent_purchases.group(held, row)
    notes = talent_purchases.reminders(call.tx, call.character, row, back=True)
    call.tx.execute("DELETE FROM im_talents WHERE talent_id=? AND character_id=?", (row["talent_id"], call.character))
    lines = [Line("talent_drop", talents.label(r), None, row=r["talent_id"]) for r in removed]
    lines.extend(Line("talent_warning", None, note) for note in notes)
    _changed(call, held, talents.rows(call.tx, call.character), lines)
    return lines


def _form(call, change):
    fields = {f.key: str(f.value or "").strip() for f in change.fields}
    name = fields.get("talent_name", "")
    match = re.fullmatch(r"#([0-9]{1,3})(?: +(.+))?", name)
    legacy = None
    if match:
        legacy = int(match[1])
        text, = call.tx.execute("SELECT talents FROM im_sheets WHERE character_id=?", (call.character,)).fetchone()
        parts = talents.legacy_parts(text)
        if not 1 <= legacy <= len(parts):
            return refuse("talent_legacy_missing")
        name = match[2] or parts[legacy-1]
    key = content().talents.names.get(name.casefold())
    count = fields.get("talent_count", "") or "1"
    if not re.fullmatch("[0-9]{1,3}", count):
        return refuse("talent_count")
    source = fields.get("talent_source", "").lower() or "play"
    return take(call, key, option=fields.get("talent_option", ""), subject=fields.get("talent_subject", ""),
                source=source.removesuffix(" gm"), count=int(count), legacy=legacy,
                approved=source.endswith(" gm"), manual=True)


def buy(call, change):
    """A talent bought with XP in play (core pp. 90, 102): Take on the XP section's list, or its option form.
    The taking, its effects and the XP are one event (imbot/experience.py::buy_talent)."""
    data = content().talents
    if change.kind == "take":
        if change.fields or change.data.get("list") != xp_sheet.TALENTS:
            return Outcome("refused", Msg("sheet_invalid"))
        key, option, subject = change.data.get("entry"), "", ""
    else:
        fields = {f.key: f for f in change.fields}
        if (len(fields) != len(change.fields) or not fields.keys() <= set(xp_sheet.TALENT_FIELDS)
                or any(f.row is not None or f.op not in ("set", "clear") for f in change.fields)):
            return Outcome("refused", Msg("sheet_invalid"))
        name, option, subject = (str(getattr(fields.get(k), "value", "") or "").strip() for k in xp_sheet.TALENT_FIELDS)
        key = data.names.get(name.casefold())
    if not isinstance(key, str) or key not in data.entries:
        return Outcome("refused", Msg("xp_talent_unknown"))
    if waiting := talent_requests.waiting(call.tx, call.character).get(key):
        return Outcome("refused", Msg("request_duplicate", number=waiting))
    return purchase(call, key, option, subject)


def purchase(call, key, option, subject, *, approval=None):
    data = content().talents
    sheet = talents.Sheet.read(call.tx, call.character)
    row, needs = talents.purchase(sheet, key, option, subject)
    if isinstance(row, str):
        return Outcome("refused", talent_sheet.refusal(row, needs, data.entries[key], sheet))
    if why := corruption.talent_busy(call.tx, call.character, [row], drawing=True):
        return Outcome("refused", why)
    item = data.entries[key]

    notes = talent_purchases.reminders(call.tx, call.character, row, back=False)

    def taking(call, key, *, apply):
        if not apply:
            return advancement.Talent(True, row["taking"] - 1, item["maximum"] or None)
        # talents.purchase decided this taking under the same lock, including what the GM allows and the ceilings.
        lines = take(call, key, option=row["option"], subject=row["subject"], source="xp", approved=True, event=False)
        if isinstance(lines, Outcome):
            return lines
        return [*lines, *(Line("talent_warning", None, note) for note in notes)]
    if approval:
        if row["taking"] != approval["taking"] or talents.label(row) != approval["label"]:
            return Outcome("refused", Msg("request_step"))
        recorded = {tuple(pair) for pair in approval.get("checks", ())}
        extra = [pair for pair in needs if pair not in recorded]
        if extra:
            return Outcome("refused", Msg("request_new", check=talent_sheet.review_lines(extra)))
        return experience.buy_talent(call, key, talents.label(row), taking, note=render("request_signed"), approval=True)
    if needs and (cid := talent_requests.campaign(call.tx, call.character)):
        reasons = talent_sheet.review_lines(needs)
        options = "".join("\n" + line for line in (reasons, *notes))
        result = experience.buy_talent(call, key, talents.label(row), taking, options=options, request=cid)
        if isinstance(result, Outcome):
            return result
        return talent_requests.hold(call, cid, row, -result.amount, needs)
    lines, said = talent_sheet.gm_lines(needs)
    options = "".join("\n" + line for line in (*lines, *notes))
    return experience.buy_talent(call, key, talents.label(row), taking, note=" · ".join(said), options=options)


def use(call, row, *, restore=False):
    available = talents.reset(row)
    if not available or (not row["used"] if restore else row["used"]):
        return None
    new = int(not restore)
    call.tx.execute("UPDATE im_talents SET used=? WHERE talent_id=? AND character_id=?",
                    (new, row["talent_id"], call.character))
    return Line("talent_used", row["used"], new, talents.label(row), row["talent_id"])


def start_session(call):
    # Core p. 220, R26. Both entry points use the same quote and reset.
    if combatants.card(call.tx, call.character):
        return Outcome("refused", Msg("npc_no_fate"))
    old = balance(call.tx, call.character)
    new = old.session()
    if not call.confirmed:
        shown = payments.balances(old, new)
        question = render("fate_session", **shown)
        if call.authority == "owner":
            name, = call.tx.execute("SELECT name FROM characters WHERE character_id=?", (call.character,)).fetchone()
            question = render("cast_sheet", name=escape_markdown(name), sheet=call.character) + "\n" + question
        if any(talents.reset(r) == "session" for r in talents.rows(call.tx, call.character)):
            question += " " + render("talent_session")
        return Outcome("needs", need=Need(("session",), question, shown))
    payments.save(call.tx, call.character, new)
    payments.revise(call.tx, call.character)
    call.journal.event("session", call.character, lines=payments.lines(old, new) + new_session(call))
    return Outcome("done", redraw=(f"sheet:{call.character}",))


def new_session(call):
    return tuple(use(call, row, restore=True) for row in talents.rows(call.tx, call.character)
                 if row["used"] and talents.reset(row) == "session")


def make(call, change):
    data = change.data
    if change.kind == "edit" and data.get("form") == "take_talent":
        return _form(call, change)
    if data.get("section") != "talents":
        return None
    held = talents.rows(call.tx, call.character)
    row = next((r for r in held if r["talent_id"] == data.get("row")), None)
    if not row:
        return refuse("talent_gone")
    number = row["talent_id"]
    if change.kind in ("talent_use", "talent_reset"):
        line = use(call, row, restore=change.kind == "talent_reset")
        return done(call, [line], number) if line else refuse("talent_unavailable")
    if change.kind != "remove" or not talents.removable(held, row):
        return refuse("talent_order")
    if xp_sheet.returnable(call.tx, call.character, row):
        return refuse("xp_talent_paid")  # its XP comes back only through the log's Take back
    removed = [r for r in held if r == row or r["parent_id"] == number]
    if why := corruption.talent_busy(call.tx, call.character, removed):
        return Outcome("refused", why)
    if not call.confirmed:
        names = ", ".join(escape_markdown(talents.label(r)) for r in removed)
        prompt = render("talent_remove", choices=names)
        if warning := xp_sheet.paid_talent(call.tx, call.character, row):
            prompt += " "+warning
        return Outcome("needs", need=Need(("remove",), prompt, {"row": number}))
    call.tx.execute("DELETE FROM im_talents WHERE talent_id=? AND character_id=?", (number, call.character))
    lines = [Line("talent_drop", talents.label(r), None, row=r["talent_id"]) for r in removed]
    _changed(call, held, talents.rows(call.tx, call.character), lines)
    return done(call, lines)


def tell(changes, public):
    output = []
    for change in changes:
        key = change["key"]
        if key == "talent_pair":
            if not public:
                output.append(escape_markdown(change["new"]))
            elif render("corr_row_change") not in output:
                output.append(render("corr_row_change"))
        elif key == "talent_draw" or not public and key.startswith("talent_"):
            output.append(render(key + "_line", row=change["row"], old=escape_markdown(str(change["old"])),
                                 new=escape_markdown(str(change["new"])), asked=escape_markdown(str(change["asked"]))))
    return output
