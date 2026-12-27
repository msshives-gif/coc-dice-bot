"""Personal details and final checks (core pp. 81–90, 362, Guide pp. 60–61)."""
from dataclasses import replace

from engine.table import contracts as c
from engine.table.steps import Control, Panel, Step
from engine.text.i18n import render
from engine.text.post_text import escape_markdown
from imbot import gear_sheet, outfitting, talents, xp_sheet
from imbot.content import content

TITLES = dict(kit="Equipment", story="Adding detail", answers="Questions", final="Finishing touches",
              xp="Creation XP")
LABELS = dict(name="Name", age="Age", height="Height", eyes="Eyes", colour="Hair colour", style="Hair style",
              feature="Distinguishing features", short="Short-term goal", long="Long-term goal",
              bond="Connections", omen="Divination", hand="Dominant hand")
STORY = ("name", "short", "long", "bond")
LOOK = ("age", "height", "eyes", "colour", "style")
BONDS = "Discuss goals with the GM. Agree ties to a player and patron. Replace a tie if the other player objects."
OMEN = ("If the GM agrees your death fits the Divination, your next character gets half this character’s "
        "total XP. Record that separate award by hand with /xp award after handoff (p. 89).")
SUITABILITY = "Ask the GM whether learning this training fits your character, even without a listed requirement."


def unsettled(tx, n):
    """Guide p. 66, core pp. 222–223. Only held grants count, never superseded history."""
    data = content()
    marks = {(r["side"], r["max"]) for r in data.creation["manual_results"]}
    for row in talents.rows(tx, n):
        if talents.effects(row).get("mutate"):
            faces = tx.execute("SELECT dice FROM im_creation_rolls WHERE character_id=? AND step=? ORDER BY ordinal",
                               (n, "talent_"+row["entry"])).fetchall()
            if len(faces) != 2:
                return True
            for side, (face,) in zip(("positive", "negative"), faces):
                if not face.isdecimal() or len(face) > 3 or not 1 <= int(face) <= 100:
                    return True
                end = next(r["max"] for r in data.talents.mutations if int(face) <= r["max"])
                if (side, end) in marks:
                    return True
    return False


def paid_advance(tx, n):
    return bool(tx.execute("SELECT 1 FROM im_xp_active WHERE character_id=? AND amount<0 "
                           "AND target NOT LIKE 'talent:%'", (n,)).fetchone())


def warnings(tx, n):
    if unsettled(tx, n):
        if paid_advance(tx, n):
            yield render("build_reverse")
        yield render("build_manual")


def payments(tx, n):
    for row in talents.rows(tx, n):
        if warning := xp_sheet.paid_talent(tx, n, row):
            yield escape_markdown(talents.label(row))+" · "+warning


def values(tx, n, step):
    return dict(tx.execute("SELECT field,value FROM im_details WHERE character_id=? AND section=?", (n, step)))


def store(tx, n, step, **fields):
    for key, value in fields.items():
        tx.execute("INSERT INTO im_details VALUES(?,?,?,?) ON CONFLICT(character_id,section,field) "
                   "DO UPDATE SET value=excluded.value", (n, step, key, value))


def clear(tx, n, step):
    tx.execute("DELETE FROM im_details WHERE character_id=? AND section=?", (n, step))


def pending(tx, n):
    return values(tx, n, "preview")


def totals(tx, n):
    earned, spent = xp_sheet.totals(tx, n)
    award, = tx.execute("SELECT coalesce(sum(xp),0) FROM im_steps WHERE character_id=?", (n,)).fetchone()
    return award, earned, spent


def order(tx, n, available):
    for key, title in TITLES.items():
        saved = values(tx, n, key)
        ready = "done" in saved
        need = "Check and accept this step"
        if key == "kit":
            summary = f"{outfitting.cash(tx, n)} solars left · {len(outfitting.bought(tx, n))} purchases"
        elif key == "xp":
            award, _, spent = totals(tx, n)
            summary = xp_sheet.balance(award, spent)
            if pending(tx, n):
                ready = False
                need = "Save or cancel the pending purchase"
        elif key == "final":
            summary = " · ".join(saved.get(x, "") for x in ("hand", "omen")).strip(" ·")
            if not saved.get("hand"):
                need = "Choose your dominant hand"
                ready = False
        else:
            count = sum(1 for field, value in saved.items() if field != "done" and value.strip())
            summary = render("build_entry" if count == 1 else "build_entries", count=count)
        yield Step(key, title, escape_markdown(summary or "—"), () if ready else (need,), available)
        available = available and ready


def measurements(tx, n):
    from imbot.sheet import derived  # the sheet also reads these answers
    v = derived(tx, n)
    load = gear_sheet.load(tx, n)
    fate, = tx.execute("SELECT fate_total FROM im_sheets WHERE character_id=?", (n,)).fetchone()
    from imbot.creation import bonuses
    extra = sum(content().talents.entries[key]["effects"].get("fate", 0) for key, _ in bonuses(tx, n) if key)
    pending = f" (includes +{extra} pending at handoff)" if extra else ""
    return (f"Maximum Wounds {v['maximum']} · Critical allowance {v['allowance']} · "
            f"Initiative {v['initiative']} · Fate {fate+extra}{pending} · Load {load.total}/{load.limit}")


def labels():
    return {**LABELS, **{f"q{i}": q for i, q in enumerate(content().creation["questions"])}}


def shown(tx, n):
    for key in ("story", "answers", "final"):
        rows = values(tx, n, key)
        for field, label in labels().items():
            if field in rows and rows[field] and field not in ("name", "hand"):
                yield label, escape_markdown(rows[field])


def _form(key, title, names, saved):
    fields = [c.FormField(k, "", caption=labels()[k], required=k == "name",
                          maximum=70 if k == "name" else 300, initial=saved.get(k) or None) for k in names]
    return Control(key, title, tuple(fields))


def tables():
    data = content().creation
    return [*data["detail_charts"], *data["detail_dice"]]


def _roll_menu():
    choices = tuple(c.Entry(str(i), r["title"], render("build_roll_name") if r["group"] == "name" else LABELS[r["group"]])
                    for i, r in enumerate(tables())
                    if r["group"] != "omen")
    return Control("roll", "Roll a detail", choices=choices)


def suggestions(detail):
    if detail != "ideas":
        return Control("ideas", "Suggest", detail="ideas")
    lines = [f"{r['name']} · {r['origin']} / {r['faction']} / {r['role']}" for r in content().creation["archetypes"]]
    return Panel(page=c.Page("Ideas only · check requirements before choosing", (), tuple(lines), "", ()))


def panel(tx, n, key):
    from imbot import starting_xp  # purchase rules use the sheet and this module
    if key == "kit":
        return outfitting.panel(tx, n)
    if key == "xp":
        return starting_xp.panel(tx, n)
    saved = values(tx, n, key)
    lines = []
    controls = []
    done = Control("done", "Accept step")
    if key == "story":
        saved.setdefault("name", tx.execute("SELECT name FROM characters WHERE character_id=?", (n,)).fetchone()[0])
        controls = [_roll_menu(), _form("story", "Name, goals and connections", STORY, saved),
                    _form("look", "Appearance", LOOK, saved), _form("mark", "Features", ("feature",), saved)]
        lines += [BONDS, "Rolls are public and replace that field. Connections accumulate. Edit to personalise."]
    elif key == "answers":
        names = [f"q{i}" for i in range(len(content().creation["questions"]))]
        for i in range(0, len(names), 5):
            controls.append(_form(f"answer{i}", f"Questions {i+1}–{min(i+5,len(names))}", names[i:i+5], saved))
        lines.append("Optional. Change earlier steps from Review.")
        for k in names:
            saved.setdefault(k, "")
    else:
        lines += [*warnings(tx, n), measurements(tx, n), "Divination is optional. Agree the method with the GM. "
                  "Roll once in public or choose. Editing replaces the omen but keeps the roll in history.", OMEN]
        controls = [Control("hand", "Dominant hand", choices=(c.Entry("left", "Left"), c.Entry("right", "Right"))),
                    _form("omen", "Choose Divination", ("omen",), saved)]
        used = tx.execute("SELECT 1 FROM im_creation_rolls WHERE character_id=? AND step='final'", (n,)).fetchone()
        chart = next(r for r in tables() if r["group"] == "omen")
        options = tuple(c.Entry(str(i), row["text"]) for i, row in enumerate(chart["rows"]))
        controls.append(Control("select", "Pick a Divination", choices=options))
        controls.append(Control("omen_roll", "Roll Divination", disabled=bool(used or saved.get("omen"))))
        done = replace(done, disabled=not saved.get("hand"))
    lines.extend(label+" · "+escape_markdown(saved[k] or "—") for k, label in labels().items() if k in saved)
    return Panel((*controls, done), c.Page("", (), tuple(lines), "", ()))


def roll(call, step, choice, record):
    """Core pp. 82–84, 86, 89, Guide pp. 60–61. Show discarded faces too."""
    row = tables()[int(choice)] if step == "story" else next(r for r in tables() if r["group"] == "omen")
    group = row["group"]
    if "dice" in row:
        faces = call.dice(row["dice"], row["sides"])
        total = sum(faces)+row["base"]
        answer = f"{total//12} ft {total%12} in" if group == "height" else str(total)
    else:
        faces = []

        def pick():
            face, = call.dice(1, 100)
            faces.append(face)
            return next(r["text"] for r in row["rows"] if r["max"] >= face)

        answer = pick()
        if row["repeat"] and faces[0] > row["rows"][-2]["max"]:
            pair = []
            while len(pair) < 2 and len(faces) < 100:
                text = pick()
                if faces[-1] <= row["repeat"]:
                    pair.append(text)
            answer = " / ".join(pair) if len(pair) == 2 else "Resolve remaining rolls with the GM"
    record(call, step, row["title"], ", ".join(map(str, faces)), answer)
    if group == "bond":
        previous = values(call.tx, call.character, step).get(group)
        if previous:
            answer = previous+" / "+answer
    return group, answer
