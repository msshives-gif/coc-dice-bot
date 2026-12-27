"""XP on the private sheet. The log keeps signed amounts and original terms, including on a copy."""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

from engine.table import audience
from engine.table.journal import Line
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot import advancement as rules
from imbot.content import content, find_name
from imbot.payments import revise
from imbot.sheet import special_label
from imbot.subjects import specialisation
from imbot import corruption, talent_purchases
from imbot.talent_purchases import IN_PLAY, NAMED
from imbot.xp_sheet import AWARD_LIMIT, FIELDS, balance, special_key, summary, totals


@dataclass(frozen=True)
class Move:
    target: str
    label: str
    amount: int  # change in available XP
    previous: int | None = None   # None distinguishes adding a row from training an existing row at zero
    current: int | None = None
    note: str = ""
    refund_of: int | None = None
    reverts: int | None = None
    row: int | None = None


def _refuse(code, **params):
    return Outcome("refused", Msg(code, **params))


def _quote(call, move, check="", options="", *, approval=False, request=None):
    if corruption.threshold_field(move.target) and (why := corruption.busy(call.tx, call.character)):
        return Outcome("refused", why)
    earned, spent = totals(call.tx, call.character)
    left = earned - spent
    if left + move.amount < 0:
        if not move.target:
            blocked = None
            for (number,) in call.tx.execute(
                    "SELECT entry FROM im_xp_active WHERE character_id=? AND amount<0 ORDER BY entry DESC",
                    (call.character,)):
                back = _refund_move(call, number)
                if isinstance(back, Move):
                    return _refuse("xp_committed", left=left, cost=-move.amount,
                                   label=escape_markdown(back.label or back.note), price=back.amount)
                if back.why.code in NAMED and blocked is None:
                    blocked = back
            return blocked or _refuse("xp_unavailable")
        return _refuse("xp_short", price=-move.amount, left=left, options=options)
    if call.confirmed or approval:
        return move
    name, = call.tx.execute("SELECT name FROM characters WHERE character_id=?", (call.character,)).fetchone()
    shown = dict(name=escape_markdown(name), sheet=call.character, label=escape_markdown(move.label),
                 old=move.previous or 0, new=move.current or 0, cost=abs(move.amount), left=left,
                 after=left + move.amount, note=escape_markdown(move.note))
    if move.target in ("", "manual"):
        if move.target:
            code = "xp_manual_back" if move.refund_of else "xp_manual_confirm"
            spent -= move.amount
        else:
            code = "xp_award_back" if move.refund_of else "xp_award_confirm"
            earned += move.amount
        text = render(code, **shown) + "\n" + balance(earned, spent)
    else:
        if request is not None:
            text = render("request_price", campaign=request, **shown)
        else:
            text = render("xp_confirm_return" if move.refund_of else "xp_confirm", **shown)
    text += options
    if move.note and (move.refund_of or not move.target.startswith("talent:")):
        # A talent's GM line asks before Confirm; the note says afterwards what the player confirmed.
        text += "\n" + shown["note"]
    if check:
        text += "\n" + render("xp_check", requirement=escape_markdown(check))
    # Bind the exact entry and specialisation as well as the words and price.
    shown.update(terms=text, target=move.target, row=move.row, entry=move.refund_of)
    return Outcome("needs", need=Need(("xp",), text, shown))


def _training(call, parent, name, subject, adjustment, source, quote):
    data = content()
    skill = data.skills[parent]
    check = skill["requirement"]
    row = old = None
    if not name:
        found = call.tx.execute("SELECT advances FROM im_skills WHERE character_id=? AND name=?",
                                (call.character, parent)).fetchone()
        old = found[0] if found else None
        key, label = "steps:"+parent, parent
    else:
        # pp. 90, 92. Access to restricted and custom training is the GM's decision.
        spec = specialisation(skill, name)
        if spec:
            name = spec["name"]
            if spec["subject"] != bool(subject):
                return _refuse("subject_required") if spec["subject"] else _refuse("subject_unwanted")
            check = " ".join(dict.fromkeys(filter(None, (check, spec["requirement"]))))
        else:
            check = " ".join(filter(None, (check, render("xp_custom"))))
        for rid, existing, topic, count in call.tx.execute(
                "SELECT specialisation_id,name,subject,advances FROM im_specialisations WHERE character_id=? AND skill=?",
                (call.character, parent)):
            if (existing.casefold(), topic.casefold()) == (name.casefold(), subject.casefold()):
                row, old, name, subject = rid, count, existing, topic
                break
        key, label = special_key(parent, name, subject), special_label(parent, name, subject)

    base = price = rules.training_price(data, old or 0)
    choices = rules.alternatives(data, parent, name, old or 0)
    options = note = ""
    if choices:
        lines = [render("xp_option", source=escape_markdown(k), change=abs(v-base), cost=v)
                 for k, v in choices.items()]
        options = "\n" + render("xp_options" if quote is _quote else "build_options", choices=" · ".join(lines))
    if adjustment is not None or source:
        selected = find_name(choices, source)
        if not selected or adjustment != abs(choices[selected]-base):
            return _refuse("xp_training", options=options)
        price = choices[selected]
        note = render("xp_boon" if price < base else "xp_extra", boon=selected, discount=adjustment, base=base)
        options = "\n" + render("xp_agree")
    return quote(call, Move(key, label, -price, old, (old or 0)+1, note, row=row), check, options)


def dependency(call, skill, name=""):
    """A waiver at acquisition cannot be assumed later. Core pp. 90, 92, 94, 96, 101."""
    for (parent, spec), requires in content().xp_prerequisites:
        if requires != (skill, name):
            continue
        found = call.tx.execute("SELECT subject FROM im_specialisations WHERE character_id=? "
                                "AND skill=? AND name=? AND advances>0 ORDER BY specialisation_id LIMIT 1",
                                (call.character, parent, spec)).fetchone()
        if found:
            label = special_label(parent, spec, found[0])
            needed = special_label(skill, name, "") if name else skill
            return Msg("xp_dependency", training=escape_markdown(label), required=escape_markdown(needed))


def spend(call, fields, *, quote=_quote):
    """One typed purchase. Invoked for both the question and its locked recheck."""
    values = {}
    for edit in fields:
        if (edit.key not in FIELDS or edit.key in values or edit.row is not None or edit.op != "set"
                or not isinstance(edit.value, str) or len(edit.value) > FIELDS[edit.key]
                or not edit.value.isprintable()):
            return _refuse("xp_input")
        values[edit.key] = edit.value.strip()
    typed, name, subject, reduction, boon = (values.get(k, "") for k in FIELDS)
    if (not typed or ":" in name+subject or subject == "-" or (subject and not name)
            or (reduction and not reduction.isdecimal())):
        return _refuse("xp_input")
    discount = int(reduction) if reduction else None
    data = content()
    parent = find_name(data.skills, typed)
    try:
        if parent:
            return _training(call, parent, name, subject, discount, boon, quote)
        short = next((k for k, v in data.characteristics.items()
                      if typed.casefold() in (k.casefold(), v.casefold())), None)
        if not short or name:
            return _refuse("xp_input")
        if reduction or boon:
            return _refuse("xp_training", options="")
        row = call.tx.execute("SELECT score FROM im_characteristics WHERE character_id=? AND short_name=?",
                              (call.character, short)).fetchone()
        old = row[0] if row else None
        price = rules.characteristic_price(data, old)
        return quote(call, Move("stat:"+short, data.characteristics[short], -price, old, old+1))
    except rules.Limit as error:
        return _refuse(str(error), limit=rules.HUMAN_MAX)


def refund(call, entry):
    move = _refund_move(call, entry)
    if isinstance(move, Outcome):
        return move
    extra = talent_purchases.taking_back(call.tx, call.character, entry) if move.target.startswith("talent:") else ""
    return _quote(call, move, options=extra)


def blocker(tx, character, entry):
    """The refusal of a Take back that names what to undo first, or None. Read only (imbot/xp_sheet.py greys)."""
    move = _refund_move(SimpleNamespace(tx=tx, character=character), entry)
    if isinstance(move, Outcome) and isinstance(move.why, Msg) and move.why.code in NAMED:
        return move.why


def _refund_move(call, entry, *, whole_step=False):
    """Only the latest live purchase of this target. A later advance depends on its price band or ordinal."""
    if type(entry) is not int or not 0 < entry < 2**63:
        return _refuse("xp_unavailable")
    paid = call.tx.execute(f"SELECT -amount FROM im_xp_active p WHERE character_id=? AND entry=? "
                           f"AND target LIKE 'talent:%' AND NOT {IN_PLAY}", (call.character, entry)).fetchone()
    if paid:
        return _refuse("build_debit", amount=paid[0])
    found = call.tx.execute("""
        SELECT p.target,p.label,p.amount,p.previous,p.current,p.note,p.event_id,e.character_id,e.authority
        FROM im_xp_active p JOIN events e USING(event_id)
        WHERE p.character_id=? AND p.entry=? AND (p.target='manual' OR NOT EXISTS (
            SELECT 1 FROM im_xp_active later WHERE later.character_id=p.character_id
            AND later.target=p.target AND later.entry>p.entry))""", (call.character, entry)).fetchone()
    if not found:
        return _refuse("xp_unavailable")
    target, label, amount, before, after, note, event, owner, authority = found
    row = None
    if target in ("", "manual"):
        pass  # These entries only change the balances.
    elif target.startswith("talent:"):
        if authority in audience.gm_roles():
            note = ""  # The GM approved the purchase. The holder alone takes it back.
        if why := talent_purchases.blocked(call.tx, call.character, entry):
            return Outcome("refused", why)
    elif target.startswith("spec:"):
        result = call.tx.execute("SELECT specialisation_id,advances FROM im_specialisations "
                                 "WHERE character_id=? AND skill=? AND name=? AND subject=?",
                                 (call.character, *target.split(":")[1:])).fetchone()
        if not result or result[1] != after:
            return _refuse("xp_unavailable")
        row = result[0]
    else:
        kind, key = target.split(":", 1)
        sql = {"stat": "SELECT score FROM im_characteristics WHERE character_id=? AND short_name=?",
               "steps": "SELECT advances FROM im_skills WHERE character_id=? AND name=?"}.get(kind)
        result = sql and call.tx.execute(sql, (call.character, key)).fetchone()
        if not result or result[0] != after:
            return _refuse("xp_unavailable")
    if not whole_step and not before and target.startswith(("steps:", "spec:")):
        if reason := dependency(call, *target.split(":")[1:3]):
            return Outcome("refused", reason)
    if target.startswith(("stat:", "steps:", "spec:")):
        if reason := talent_purchases.lowered(call.tx, call.character, target, before):
            return Outcome("refused", reason)
    # A copied purchase refers to its source for provenance only. Never reverse the source's own event.
    return Move(target, label, -amount, after, before, note, entry,
                event if owner == call.character else None, row)


def entry(call, amount, reason, *, manual):
    """A1, p. 312. GM awards and standalone entries use the same arithmetic and quote."""
    if (type(amount) is not int or not 1 <= amount <= AWARD_LIMIT or not isinstance(reason, str)
            or not reason.isprintable() or len(reason) > 100
            or (manual and not reason.strip())
            or (not manual and totals(call.tx, call.character)[0] + amount >= 2**63)):
        return _refuse("xp_amount")
    move = Move("manual" if manual else "", "", -amount if manual else amount, note=reason.strip())
    return _quote(call, move)


def buy_talent(call, key, label, take, *, note="", options="", approval=False, request=None):
    """A talent bought in play (core pp. 90, 102). take(call, key, apply=False) reads the option's eligibility,
    count and limit as a Talent, or returns a refusal. With apply=True it adds the taking and returns its event
    lines, or a refusal. Both calls stay in this action's transaction. The option is part of the confirmed change:
    the label names it. `note` goes on the log line, `options` (what needs the GM) under the price.
    """
    try:
        talent = take(call, key, apply=False)
        if isinstance(talent, Outcome):
            return talent
        price = rules.talent_price(content(), talent)
    except rules.Limit as error:
        return _refuse(str(error))
    change = _quote(call, Move("talent:"+key, label, -price, talent.takings, talent.takings+1, note),
                    options=options, approval=approval, request=request)
    if isinstance(change, Outcome):
        return change
    if request is not None:
        return change  # The owner confirmed a request. Only approval goes on to take and pay.
    lines = take(call, key, apply=True)
    if isinstance(lines, Outcome):
        if lines.status != "refused":
            raise ValueError("A successful taking must return the changes for the XP event")
        return lines
    result = record(call, change, lines)
    from imbot import talent_changes  # talent purchases use this ledger
    return talent_changes.close_taken(call, result, lines)


def record(call, move, changes=()):
    """One event, one entry and one revision with the value change, or none on rollback."""
    tx, character = call.tx, call.character
    earned, spent = totals(tx, character)
    left = earned-spent
    if move.target:
        spent -= move.amount
    else:
        earned += move.amount
    tx.execute("UPDATE im_sheets SET xp_earned=?,xp_spent=? WHERE character_id=?", (earned, spent, character))
    entry, = tx.execute("SELECT coalesce(max(entry),0)+1 FROM im_xp_log WHERE character_id=?", (character,)).fetchone()
    text = summary(move.target, move.label, move.amount, move.previous, move.current, move.note, move.refund_of)
    lines = (Line("xp", left, earned-spent, text+"\n"+balance(earned, spent)), *changes)
    if move.refund_of:
        event = call.journal.event("xp_refund", character, lines=lines, reverts=move.reverts)
    elif move.target == "manual":
        event = call.journal.event("xp_manual", character, reason=move.note, lines=lines)
    elif not move.target:
        event = call.journal.event("xp_award", character, reason=move.note, lines=lines)
    else:
        event = call.journal.event("xp_spend", character, lines=lines)
    tx.execute("INSERT INTO im_xp_log(character_id,entry,event_id,target,label,amount,previous,current,note,refund_of) "
               "VALUES (?,?,?,?,?,?,?,?,?,?)", (character, entry, event, move.target, move.label, move.amount,
                                               move.previous, move.current, move.note, move.refund_of))
    revise(tx, character)
    return Outcome("done", redraw=(f"sheet:{character}", f"row:{entry}"))
