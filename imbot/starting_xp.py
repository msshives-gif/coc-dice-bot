"""Creation purchases (core pp. 48, 74, 90–92, 102). Price and apply through the ordinary XP writers."""
from dataclasses import replace

from engine.table import contracts as c
from engine.table.records import Outcome
from engine.table.steps import Control, Panel, Preview
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from imbot import advancement, details, experience, talents, xp_sheet
from imbot.content import content, find_name
from imbot.subjects import specialisation
from imbot.talent_content import valid_topic


def _form(kind, values):
    if kind == "advance":
        fields = xp_sheet.form().fields
    else:
        fields = tuple(c.FormField(k, "", required=k == "talent", maximum=60, caption=label)
                       for k, label in (("talent", "Talent name"), ("option", "Option if required"),
                                        ("subject", "Subject or discipline if required")))
    return tuple(replace(f, caption=f.caption or render("field_"+f.key), initial=values.get(f.key) or None)
                 for f in fields)


def panel(tx, n):
    pending = details.pending(tx, n)
    if pending:
        kind = pending["kind"]
        if kind == "advance" and details.unsettled(tx, n):
            return Panel((Control("cancel", "Cancel"),), c.Page("", (), ("Cancel this proposal.", *details.warnings(tx, n)), "", ()))
        edit = Control(kind, "Edit again", _form(kind, pending))
        preview = Preview(Control("save", "Save"), edit, Control("cancel", "Cancel"))
        directions = ("Leaving keeps this proposal. Use Edit again for another price. For a combined cost "
                      "Cancel, then Review → Continue to editor. Agree the adjustment with the GM and use /xp manual.")
        return Panel(page=c.Page("Check purchase", (), (pending["terms"], directions), "", ()), preview=preview)
    award, _, spent = details.totals(tx, n)
    lines = [*details.warnings(tx, n), "Unspent creation XP stays on your sheet.", details.SUITABILITY,
             "Each Save pays the displayed price. Redo returns all purchases in this step.",
             "Ask the GM about waivers, disputed repeats or powers. Use the editor and /xp manual after handoff."]
    lines += [f"{escape_markdown(label)} · {-amount} XP" for label, amount in tx.execute(
        "SELECT label,amount FROM im_xp_active WHERE character_id=? AND amount<0 ORDER BY entry", (n,))]
    return Panel((Control("advance", "Price advance", _form("advance", {}), disabled=spent >= award or details.unsettled(tx, n)),
                  Control("talent", "Price talent", _form("talent", {}), disabled=spent >= award),
                  Control("redo", "Redo", disabled=not spent), Control("done", "XP ready")),
                 c.Page("", (), tuple(lines), "", ()))


def refuse(code, **params):
    return Outcome("refused", Msg(code, **params))


def _training(call, move, check="", options=""):
    if move.target.startswith(("spec:", "steps:")):
        parts = move.target.split(":")
        skill = content().skills[parts[1]]
        if len(parts) > 2:
            spec = specialisation(skill, parts[2])
            if not spec or parts[3] and not valid_topic(parts[3]):
                return refuse("build_training")
        if check:
            sheet = talents.Sheet.read(call.tx, call.character)
            need = dict(content().xp_prerequisites).get((parts[1], parts[2] if len(parts) > 2 else ""))
            access = talents.grants(sheet.held)
            granted = ":".join(parts[1:]).strip(":").casefold() in access
            if parts[1] == content().creation["creation_constants"]["restricted"] and parts[1].casefold() in access:
                # Core p. 98. Other disciplines with an additional restriction need a GM decision.
                granted = len(parts) == 2 or spec["requirement"] == skill["requirement"]
            if not granted and not (need and sheet.advances(":".join(need).rstrip(":"))):
                return refuse("build_training")
    return move, options


def _minimum(rule):
    """Core p. 102. A minimum can be nested inside alternative requirements."""
    if not rule:
        return False
    return rule[0] == "min" or (rule[0] in ("all", "any", "ambiguous") and any(map(_minimum, rule[1:])))


def _talent(call, fields):
    data = content().talents
    names = {r["name"]: k for k, r in data.entries.items()}
    key = names.get(find_name(names, fields["talent"]))
    sheet = talents.Sheet.read(call.tx, call.character)
    row = talents.prepare(sheet, key, fields["option"], fields["subject"], "xp")
    if isinstance(row, str):
        if row == "talent_creation":  # C23, core pp. 48, 90, 102. Timing needs a GM decision.
            return refuse("build_creation_only")
        reason = ("Check the option and subject. Leave unused fields blank." if row == "talent_option" else render(row))
        if row == "talent_option" and not fields["subject"]:
            item = data.entries[key]
            option = data.options[key].get(find_name(data.options[key], fields["option"]))
            if item["effects"].get("powers"):
                reason += " Enter your chosen discipline in Subject."
            elif option and option["effects"].get("topic"):
                reason += " Subject · "+sheet.work(option["summary"])
            elif item["option"] == "subject":
                reason += " Subject · "+sheet.work(item["summary"])
            elif item["option"] in ("pair", "choice_subject"):
                reason += " "+render("talent_kind_"+item["option"])
        if row == "talent_option" and data.options[key]:
            reason += " Options · "+", ".join(data.options[key])
        return refuse("build_talent", reason=reason)
    item = data.entries[key]
    level = data.levels[key].get(row["taking"], {})
    if (_minimum(item["requirements"]) or _minimum(level.get("requirements"))) and details.unsettled(call.tx, call.character):
        return refuse("build_manual")
    if warnings := sheet.warnings(row):
        return refuse("build_talent", reason=" ".join(warnings))
    count = row["taking"]-1
    price = advancement.talent_price(content(), advancement.Talent(True, count, item["maximum"] or None))
    return experience.Move("talent:"+key, talents.label(row), -price, count, count+1), ""


def credit(call):
    award, earned, _ = details.totals(call.tx, call.character)
    if award and not earned:
        experience.record(call, experience.Move("", "", award, note="Guided creation"))


def change(call, key, fields, apply_move, take):
    tx, n = call.tx, call.character
    if key == "redo":
        return undo(call, apply_move)
    if key == "cancel":
        details.clear(tx, n, "preview")
        return
    saved = details.pending(tx, n)
    if key == "save":
        kind = saved["kind"]
        fields = {f.key: saved[f.key] for f in _form(kind, saved)}
    else:
        kind = key
    if kind == "advance":
        edits = tuple(c.Edit(k, "set", v) for k, v in fields.items())
        quoted = experience.spend(call, edits, quote=_training)
    else:
        quoted = _talent(call, fields)
    if isinstance(quoted, Outcome):
        if quoted.why.code == "xp_unpriced":
            return refuse("build_training")
        return refuse("build_advance") if quoted.why.code == "xp_input" else quoted
    move, notes = quoted
    award, _, spent = details.totals(tx, n)
    left = award-spent
    if left+move.amount < 0:
        retry = "Edit again or Cancel." if saved else "Try a different purchase with Price "+kind+"."
        retry += " For a manual cost, cancel any proposal and use Review → Continue to editor before /xp manual."
        return refuse("xp_short", price=-move.amount, left=left, options=notes+" "+retry)
    terms = (f"{escape_markdown(move.label)} · {move.previous or 0} → {move.current} · "
             f"{-move.amount} XP · {left+move.amount} left. "+escape_markdown(move.note)+notes)
    if move.target.startswith(("spec:", "steps:")):
        terms += "\n"+details.SUITABILITY
    if kind == "talent" and content().talents.entries[move.target.partition(":")[2]]["effects"].get("powers"):
        terms += "\nRecord "+("a minor power and " if not move.previous else "")+"one power of this discipline in Notes."
    if key != "save":
        details.store(tx, n, "preview", kind=kind, terms=terms, target=move.target, **fields)
        return
    if terms != saved["terms"] or move.target != saved["target"]:
        return refuse("build_reprice")
    credit(call)
    if kind == "talent":
        result = take(call, move.target.partition(":")[2], fields["option"], fields["subject"], "xp")
        if result.status != "done":
            return result
        experience.record(call, move)
    else:
        result = apply_move(call, move)
        if result.status != "done":
            return result
    details.clear(tx, n, "preview")


def undo(call, apply_move):
    """Only guided purchases can exist before handoff. Undo in reverse and preserve the log and dice."""
    tx, n = call.tx, call.character
    for entry, target, label, amount, old, new, event in tx.execute(
            "SELECT entry,target,label,amount,previous,current,CASE WHEN e.character_id=? THEN e.event_id END "
            "FROM im_xp_active p JOIN events e USING(event_id) WHERE p.character_id=? ORDER BY entry DESC", (n, n)).fetchall():
        if target.startswith("talent:"):
            key = target.partition(":")[2]
            row = tx.execute("DELETE FROM im_talents WHERE character_id=? AND entry=? AND source='xp' AND taking=?",
                             (n, key, new))
            if row.rowcount != 1:
                return refuse("xp_unavailable")
            move = experience.Move(target, label, -amount, new, old, refund_of=entry, reverts=event)
            experience.record(call, move)
        else:
            move = experience._refund_move(call, entry, whole_step=True)
            if isinstance(move, Outcome):
                return move
            result = apply_move(call, move)
            if result.status != "done":
                return result
