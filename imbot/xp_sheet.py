"""Experience section, XP totals and the sheet's permanent log."""
from engine.table import contracts as c
from engine.text.i18n import render
from engine.text.post_text import escape_markdown
from imbot import talent_purchases
from imbot.talent_purchases import IN_PLAY


PAGE = "details"
SECTION = "xp"
FORM = "spend"
TALENTS = "xp_talents"  # the picker's list of talents to buy
TALENT_FORM = "xp_talent"  # a talent's option or subject, asked before its price
TALENT_FIELDS = ("xp_talent_name", "talent_option", "talent_subject")  # the Talents form's own choice fields
FIELDS = {"xp_name": 40, "xp_spec": 32, "xp_topic": 32, "xp_discount": 9, "xp_boon": 60}
LOG = ("entry", "event_id", "target", "label", "amount", "previous", "current", "note", "refund_of")
AWARD_LIMIT = 999999999


def form():
    return c.Form(FORM, "section", tuple(
        c.FormField(key, render("hint_"+key), required=key == "xp_name", maximum=width)
        for key, width in FIELDS.items()))


def totals(tx, character):
    return tx.execute("SELECT xp_earned,xp_spent FROM im_sheets WHERE character_id=?", (character,)).fetchone()


def balance(earned, spent):
    return render("xp_balance", earned=earned, spent=spent, left=earned-spent)


def summary(target, label, amount, previous, current, note, refund_of):
    if target == "manual":
        text = render("xp_manual_returned" if refund_of else "xp_manual_spent", amount=abs(amount))
    elif not target:
        text = render("xp_award_removed" if refund_of else "xp_awarded", amount=abs(amount))
    elif refund_of:
        text = render("xp_returned", amount=amount, label=escape_markdown(label), value=current or 0)
    else:
        text = render("xp_bought", amount=-amount, label=escape_markdown(label), old=previous or 0, new=current)
    return text + (" · " + escape_markdown(note) if note else "")


def returnable(tx, character, row):
    """Whether this taking is the one a purchase in play added, still paid: its XP comes back through Take back."""
    return row["talent_id"] in talent_purchases.paid(tx, character)


def paid_talent(tx, character, row):
    """A guided-creation purchase: removing the talent leaves its XP spent."""
    if row["source"] == "xp":
        paid = tx.execute(f"SELECT -amount FROM im_xp_active p WHERE character_id=? AND target=? AND current=? "
                          f"AND NOT {IN_PLAY}", (character, "talent:"+row["entry"], row["taking"])).fetchone()
        if paid:
            return render("build_debit", amount=paid[0])


def page(tx, character, title, fields, footer, pages):
    amounts = balance(*totals(tx, character))
    rows = []
    award, = tx.execute("SELECT max(entry) FROM im_xp_active WHERE character_id=? AND target=''",
                        (character,)).fetchone()
    for n, target, label, amount, old, new, note, undo, latest, returned, played in tx.execute(f"""
            SELECT p.entry,p.target,p.label,p.amount,p.previous,p.current,p.note,p.refund_of,a.latest,u.entry,
            {IN_PLAY} FROM im_xp_log p LEFT JOIN im_advances a USING(character_id,target)
            LEFT JOIN im_xp_log u ON u.character_id=p.character_id AND u.refund_of=p.entry
            WHERE p.character_id=? ORDER BY p.entry DESC""", (character,)):
        line = summary(target, label, amount, old, new, note, undo)
        creation = target.startswith("talent:") and not played  # bought before handoff: no Take back
        active = not (undo or returned or creation)
        greyed = ()
        if returned:
            line += render("xp_reversed" if target else "xp_withdrawn")
        elif not undo and creation:
            line += " · "+render("build_debit", amount=-amount)
        elif active and target != "manual" and n != (latest if target else award):
            line += render("xp_later_talent" if target.startswith("talent:") else "xp_later" if target else "xp_later_award")
            greyed = ("refund",)
        elif active and target not in ("", "manual") and (why := _blocked(tx, character, n)):
            line += render(why.code + "_row", **why.params)
            greyed = ("refund",)
        actions = (("refund", render("xp_undo")),) if active else ()
        rows.append(c.Row(n, line, line, actions, greyed=greyed))
    # The shared card section paginates by both text length and number of choices.
    section = c.Section(SECTION, render("xp_log"), tuple(rows), empty=render("xp_empty"),
                        pick=TALENTS, pick_label=render("xp_talent_pick"),
                        buttons=(("form:"+FORM, render("form_spend")),), heading=title,
                        intro=amounts, footer=render("xp_hint"), defer_private=True)
    lines = (render("xp_heading"), amounts, render("xp_hint"))
    return c.Page(title, fields, lines, footer, pages, (section,))


def _blocked(tx, character, entry):
    """The Take back check, read only: a refusal that names what to undo first greys the row with its reason."""
    from imbot.experience import blocker  # the writer prices from the sheet, which draws this log
    return blocker(tx, character, entry)


def protected(tx, character, target):
    return tx.execute("SELECT 1 FROM im_advances WHERE character_id=? AND target=?",
                      (character, target)).fetchone() is not None


def special_key(skill, name, subject):
    # Colons are reserved in all three inputs, as in the roll subject keys.
    return f"spec:{skill}:{name}:{subject}"
