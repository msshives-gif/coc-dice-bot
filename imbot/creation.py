"""Guided drafts. The first unfinished grant, including its option, comes from the saved rows."""
from __future__ import annotations

from collections import Counter
import logging
from dataclasses import dataclass, replace

from engine.table import contracts as c, typed_box
from engine.text import limits
from engine.table.steps import Control, Panel, Step
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot import creation_content, details as personal, outfitting, talents
from imbot.content import content
from imbot.talent_content import choice_kind


TABLES = {
    "im_creation": "handed guided_revision reminders",
    "im_details": "section field value",
    "im_purchases": "ordinal name cost limited",
    "im_steps": "step method xp choice duty complete influence level contact reminders",
    "im_parts": "step short_name amount",
    "im_picks": "step slot kind value option subject",
    "im_creation_rolls": "ordinal step label dice result chart",
}
TITLES = dict(scores="Characteristics", origin="Origin", faction="Faction or duty", role="Role")
ORDER = tuple(TITLES)
PATRON = "Enter the patron’s decision (ask the GM)."
VARIANT = "For variable increases, agree the dice with the GM and adjust by hand in the editor (p. 52)."
KIT = ("Check kit weights. Agree fitting augmetics and assigning loose modifications with the GM. "
       "Check tool flaws in Gear and apply their test effects by hand.")
SUPPRESS = "This origin grants no starting Influence. Agree contacts with the GM. The GM may privately note secret positive and negative Influence."
POWERS = "Choose a discipline. Record a minor power and one power from that discipline in Notes (p. 114)."
TRAINED = "Already trained · record another minor power and a power from a known discipline in Notes (p. 76)."
RANDOM = "Optional random talent · use Roll random talent on Review after Role, or ask the GM."
MANUAL_RANDOM = "If your group uses random talents, resolve the draw with the GM and add the grant in Talents."
RESTRICTED = "The required talent is missing. Ask the GM for permission or reset your picks."


def rules():
    return content().creation["creation_constants"]


def draft_problem(tx, character):
    """None for ordinary entry, empty for a usable draft, otherwise the local reason to stop."""
    row = tx.execute("SELECT finished,revision,guided_revision FROM im_creation JOIN characters USING(character_id) "
                     "JOIN im_sheets USING(character_id) WHERE character_id=? AND handed=0", (character,)).fetchone()
    if row is None:
        return None
    if row[0] or row[1] != row[2]:
        return "finished or changed outside guided creation"
    proposal = personal.pending(tx, character)
    if proposal:
        kind = proposal.get("kind")
        required = {"talent", "option", "subject"} if kind == "talent" else set(personal.xp_sheet.FIELDS)
        if kind not in ("advance", "talent") or not required | {"terms", "target"} <= proposal.keys():
            return "incomplete purchase proposal"
    return creation_content.stored_problem(tx, content(), character)


def active(tx, character):
    return draft_problem(tx, character) == ""


def stopped(tx, character, problem):
    """Read only the recorded completion flags. Old IDs may no longer be in the catalogue."""
    logging.getLogger(__name__).warning("Guided creation stopped for sheet #%s: %s", character, problem)
    rows = records(tx, character)
    applied = [title for key, title in TITLES.items() if rows.get(key, {}).get("complete")]
    if personal.totals(tx, character)[1]:
        return Msg("build_paid_stop", applied=", ".join(applied) or "none")
    return Msg("build_stopped", applied=", ".join(applied) or "none")


def busy(tx, *characters):
    """A draft cannot enter play, including as a target or through an outstanding offer."""
    if any(type(n) is int and active(tx, n) for n in characters):
        return Msg("build_busy")


def exception_active(tx, n, field, value):
    if field.startswith("stat:"):
        return tx.execute("SELECT 1 FROM im_characteristics WHERE character_id=? AND short_name=? AND score=?",
                          (n, field[5:], value)).fetchone()
    if field == "limited":
        return tx.execute("SELECT 1 FROM im_purchases WHERE character_id=? AND name=? AND limited=1",
                          (n, value)).fetchone()
    if field.startswith("grant:"):
        step = field[6:]
        return (records(tx, n).get(step, {}).get("complete")
                and personal.values(tx, n, "grant_versions").get(step) == value)
    return False


def records(tx, character):
    return {r["step"]: dict(r) for r in tx.execute("SELECT * FROM im_steps WHERE character_id=?", (character,))}


def picks(tx, character, step):
    return [dict(r) for r in tx.execute("SELECT * FROM im_picks WHERE character_id=? AND step=? ORDER BY slot",
                                        (character, step))]


def dice(tx, character, step=None):
    return [dict(r) for r in tx.execute("SELECT * FROM im_creation_rolls WHERE character_id=? ORDER BY ordinal",
                                        (character,)) if step is None or r["step"] == step]


def show_roll(r, *, history=False):
    value = r["result"]
    if history and r["step"].startswith("talent_"):
        # The grant on the current sheet owns the disposition, even for old saved rolls.
        value = value.partition(" · ")[0]
    if r["label"].startswith("Roll "):
        value = content().creation.get(r["step"]+"s", {}).get(value, {}).get("name", value)
    return f"{r['label']} · {r['dice']} → {value}"


def package(row):
    if row["step"] == "role" and row["method"] == "prelude":
        return {"groups": []}
    if duty := row.get("duty"):
        return content().creation["duties"][duty]
    return content().creation[row["step"]+"s"][row["choice"]]


def label(kind, value):
    if kind == "held":
        return "Already held · "+label("talent", value)
    if kind != "talent":
        return value
    return " + ".join(content().talents.entries[k.partition(":")[0]]["name"] for k in value.split("+"))


def describe(p):
    return " · ".join(escape_markdown(s) for s in (label(p["kind"], p["value"]), p["option"], p["subject"]) if s)


def summary(tx, character, key, row):
    if not row:
        return "—"
    parts = [row["method"].rstrip("?"), f"{row['xp']} XP"]
    if key == "scores":
        parts.extend(f"{k} {n}" for k, n in tx.execute(
            "SELECT short_name,amount FROM im_parts WHERE character_id=? AND step='scores'", (character,)))
    elif row["choice"]:
        parts.append(content().creation[key+"s"][row["choice"]]["name"])
        if row["duty"]:
            parts.append(package(row)["name"])
        if row["influence"]:
            parts.append(f"{row['influence']} {row['level']:+} Influence")
        if row["contact"]:
            parts.append("Contact · "+row["contact"])
    return escape_markdown(" · ".join(parts))


def details(tx, character):
    rows = records(tx, character)
    if not rows:
        return []
    if draft_problem(tx, character) or creation_content.stored_problem(tx, content(), character):
        return [("Creation roll", show_roll(r, history=True)) for r in reversed(dice(tx, character))]
    result = [(title, summary(tx, character, k, rows[k])) for k, title in TITLES.items() if k in rows]
    result.extend(personal.shown(tx, character))
    result.extend(("By hand", note) for note in dict.fromkeys(reminders(tx, character, rows)))
    result.extend(("Creation roll", show_roll(r, history=True)) for r in reversed(dice(tx, character)))
    return result


def prior(tx, n, step):
    return next((r for r in dice(tx, n, step) if r["label"] == "Roll "+step), None)


def taking(tx, n, pick):
    held = Counter(r["entry"] for r in talents.rows(tx, n))
    for part in pick["value"].split("+"):
        key, _, fixed = part.partition(":")
        mode = choice_kind(content().talents.entries[key], held[key]+1)
        yield key, fixed or (pick["option"] if mode else ""), pick["subject"] if mode else ""


def access(tx, n, row, selected):
    """Core pp. 76, 97, 110. Access is to one field and topic, including a grant still being chosen."""
    unlock = package(row)["unlock"]
    sheet = talents.Sheet.read(tx, n)
    held = [t for t in sheet.held if t["entry"] == unlock]
    if not row["complete"]:
        for p in selected:
            if p["kind"] == "talent" and p["value"] == unlock and p["subject"]:
                proposed = talents.prepare(sheet, unlock, p["option"], p["subject"], row["step"])
                if isinstance(proposed, dict):
                    held.append(proposed)
    return talents.grants(held)


def unauthorized(tx, n, row, selected):
    extra = package(row).get("extra", ())
    if not extra:
        return {}
    allowed = access(tx, n, row, selected)
    pairs = {(p["value"] + ":" + p["subject"]).casefold(): p for p in selected
             if p["kind"] == "spec" and p["value"] in extra}
    return {key: p for key, p in pairs.items() if key not in allowed}


def dependency(tx, n, row):
    """A correction can invalidate an earlier permission. Keep the package visible for repair."""
    selected = picks(tx, n, row["step"])
    held = {r["entry"] for r in talents.rows(tx, n)}
    required = {part.partition(":")[0] for p in selected if p["kind"] in ("talent", "held")
                for part in p["value"].split("+")}
    waived = personal.values(tx, n, "access."+row["step"])
    if (not required <= held or unauthorized(tx, n, row, selected).keys() - waived.keys()
            or needs_permission(tx, n, selected) and not any(p["kind"] == "permission" for p in selected)):
        return "Access changed. Reset picks here or restore the earlier grant."


def repeat_note(key):
    return (label("talent", key)+" · keep the existing grant. If the GM approves a repeat, "
            "use Talents → Add by name with source creation gm after Continue.")


def step_notes(tx, n, row, selected):
    step = row["step"]
    if step == "scores":
        return
    data = package(row)
    if data.get("note") and not data.get("automatic"):
        yield data["note"]
    if step == "origin" and data.get("suppress"):
        yield SUPPRESS
    if step == "faction":
        origin = records(tx, n).get("origin")
        if origin and package(origin).get("suppress"):
            yield SUPPRESS
        elif data.get("contact"):
            yield render("standing_start")
        roll = prior(tx, n, step)
        if origin and row["method"].startswith("rolled") and roll and roll["chart"] not in ("guide", origin["choice"]):
            yield "Origin changed. Ask the GM whether to keep the faction roll or redo Faction by choice."
    if data.get("unlock"):
        yield render("build_access_hint")
    for p in selected:
        if p["kind"] == "held":
            yield TRAINED
        if p["kind"] == "talent":
            for key, option, subject in taking(tx, n, p):
                item = content().talents.entries[key]
                if item["effects"].get("powers") and not row["complete"]:
                    yield POWERS
                if item["option"] == "pair":
                    yield render("standing_cover")
                if not row["complete"]:
                    test = talents.prepare(talents.Sheet.read(tx, n), key, option, subject, step)
                    if test == "talent_repeat_gm":
                        yield repeat_note(key)
    if data.get("redirect"):
        yield render("standing_redirect")
    if any(g["kind"] in ("kit", "item") for g in data["groups"]):
        yield KIT
    yield from row["reminders"].splitlines()


def reminders(tx, n, rows, *, review=False):
    guided = active(tx, n)
    if guided:
        if personal.pending(tx, n):
            first = next(s for s in creation_steps(tx, n) if s.missing)
            if first.key != "xp":
                yield f"Complete {first.title} and any earlier unfinished steps before editing Creation XP."
            yield "Before handoff use Edit Creation XP to Save or Cancel the proposed purchase."
        yield from personal.warnings(tx, n)
    yield from personal.payments(tx, n)
    yield VARIANT
    yield render("standing_experienced")
    yield personal.BONDS
    if personal.values(tx, n, "final").get("omen"):
        yield personal.OMEN
    if review:
        yield render("build_manual_checks")
    else:
        yield from outfitting.manual(tx, n, guided=guided)
    for name, in tx.execute("SELECT label FROM im_xp_active WHERE character_id=? AND "
                            "(target LIKE 'spec:%' OR target LIKE 'steps:%') ORDER BY entry", (n,)):
        yield escape_markdown(name)+" · "+personal.SUITABILITY
    if not dice(tx, n, "bonus"):
        yield render("build_random") if review else (RANDOM if guided else MANUAL_RANDOM)
    for step, row in rows.items():
        yield from step_notes(tx, n, row, picks(tx, n, step))
    saved, = tx.execute("SELECT reminders FROM im_creation WHERE character_id=?", (n,)).fetchone()
    yield from saved.splitlines()
    for t in talents.rows(tx, n):
        if talents.effects(t).get("powers"):
            owed = "one minor power and " if t["taking"] == 1 else ""
            yield (f"Taking {t['taking']} · {escape_markdown(talents.label(t))} · record {owed}"
                   "one power from this discipline in Notes (p. 114).")
        if t["source"] == "xp":
            if content().talents.entries[t["entry"]]["option"] == "pair":
                yield render("standing_cover")
        if t["rolled"] and t["source"] in (*ORDER, "xp"):
            yield label("talent", t["entry"])+" · check these results in Talents and record GM decisions in Notes."
            yield from t["rolled"].splitlines()


def origin_options(book):
    return [r for r in content().creation["origins"].values() if r["book"] == book]


def columns(origin):
    # Core p. 55, Guide pp. 38–40, 46. The table chooses which applicable chart to use.
    return [key for key in (origin, "guide") if key in content().creation["faction_rolls"]]


def roll_options(tx, character, key):
    if key == "origin":
        return {"core": "Core", "guide": "Guide"}
    if key == "faction":
        origin = records(tx, character)["origin"]["choice"]
        return {"guide" if k == "guide" else "core": "Guide" if k == "guide" else "Core" for k in columns(origin)}
    return {}


def field(key, caption, size=60, hint="", default=None):
    return c.FormField(key, "", caption=caption, maximum=size, required=True, placeholder=hint, initial=default)


def menu(key, title, pairs):
    return Control(key, title, choices=tuple(c.Entry(value, name) for value, name in pairs))


def _spec(value):
    skill, _, name = value.partition(":")
    return next(s for s in content().skills[skill]["specialisations"] if s["name"] == name)


@dataclass
class Grant:
    kind: str
    values: list
    title: str


def grants(tx, character, row, selected):
    """Each duty replaces the entire box, even the common items and currency (pp. 55–73, Guide 50–55)."""
    data = package(row)
    held = {r["entry"] for r in talents.rows(tx, character)}
    if auto := data.get("automatic"):
        kind = "held" if auto in held else "talent"
        if selected:
            kind = selected[0]["kind"]
        yield Grant(kind, [auto], "Talent")
    for group in data["groups"]:
        kind = group["kind"]
        values = list(group["options"])
        if kind == "spec" and "unlock" in data:
            values.extend(e for e in data["extra"] if e not in values)
        for i in range(group["count"]):
            yield Grant(kind, values, f"{kind.title()} · {i+1}/{group['count']}")
    if data.get("contact"):
        yield Grant("contact", ["Contact"], render("standing_start"))
    if data.get("redirect"):
        yield Grant("influence", list(dict.fromkeys(r["influence"] for r in content().creation["factions"].values())),
                    "Influence · GM approval to change faction")


def talent_fields(tx, character, value):
    """Core pp. 102–117 and Guide pp. 62–67. Use the same taking and options as the sheet."""
    data = content().talents
    held = Counter(r["entry"] for r in talents.rows(tx, character))
    for part in value.split("+"):
        key, _, fixed = part.partition(":")
        mode = choice_kind(data.entries[key], held[key]+1)
        if not mode:
            continue
        powers = data.entries[key]["effects"].get("powers")
        lines, fields = [], []
        if powers:
            lines.append(POWERS)
        if mode == "pair":
            lines.append(render("standing_cover"))
        if mode.startswith("choice") and not fixed:
            lines.append("Options · "+", ".join(data.options[key]))
        if mode != "subject" and not fixed:
            fields.append(field("option", "Cover faction" if mode == "pair" else "Option"))
        if mode in ("subject", "choice_subject", "pair"):
            caption = "Matching duty" if mode == "pair" else "Discipline" if powers else "Subject"
            fields.append(field("subject", caption))
        if fields:
            return tuple(fields), lines
    return (), []


def more(tx, character, p):
    kind, value = p["kind"], p["value"]
    if p["option"] or p["subject"]:
        return (), []
    if kind == "talent":
        return talent_fields(tx, character, value)
    if kind == "spec" and _spec(value)["subject"]:
        return (field("subject", "Specialisation topic", 32),), []
    if kind == "contact":
        return (field("subject", render("standing_contact_label"), 130, render("standing_example")),), []
    if kind == "item":
        return (field("subject", "Your choice", 40),), []
    return (), []


def needs_permission(tx, character, selected):
    """Core pp. 55 and 98. No general skill waiver. Record a table ruling before applying."""
    required = rules()["requires"]
    if any(t["entry"] == required for t in talents.rows(tx, character)):
        return False
    if any(part.partition(":")[0] == required for p in selected if p["kind"] == "talent"
           for part in p["value"].split("+")):
        return False
    return any(p["kind"] == "skill" and p["value"] == rules()["restricted"] for p in selected)


def picked(slots, selected):
    """Earlier choices from the same list of alternatives."""
    return {p["value"] for s, p in zip(slots, selected) if s.values == slots[len(selected)].values}


def progress(tx, character, row):
    """Next input and any fixed grants preceding it. Used for display and checked again by the writer."""
    key = row["step"]
    selected = picks(tx, character, key)
    if key == "faction" and row["method"].endswith("?"):
        options = [("box", "Choose from the faction box")]
        options.extend((k, v["name"]) for k, v in content().creation["duties"].items() if v["faction"] == row["choice"])
        return selected, menu("duty", "Box or complete duty", options), []
    data = package(row)
    lines = []
    for slot, grant in enumerate(grants(tx, character, row, selected)):
        kind, values = grant.kind, grant.values
        if slot == len(selected):
            if len(values) > 1:
                if kind == "kit":
                    taken = picked(list(grants(tx, character, row, selected)), selected)
                    choices = tuple(c.Entry(v, label(kind, v), render("build_picked") if v in taken else "")
                                    for v in values)
                    return selected, Control(kind, grant.title, choices=choices), list(step_notes(tx, character, row, selected))
                options = [(v, label(kind, v)) for v in values]
                return selected, menu(kind, grant.title, options), list(step_notes(tx, character, row, selected))
            selected.append(dict(kind=kind, value=values[0], option="", subject=""))
        p = selected[slot]
        fields, notes = more(tx, character, p)
        if fields:
            return selected, Control("details", "Add details", fields, kind="step"), list(dict.fromkeys([*step_notes(tx, character, row, selected), grant.title, *notes]))
    if needs_permission(tx, character, selected):
        if selected[-1]["kind"] != "permission":
            selected.append(dict(kind="permission", value="GM permission", option="", subject=""))
        if not selected[-1]["subject"]:
            return selected, Control("details", "Add details", (field("subject", "Who allowed this training?"),), kind="step"), lines+[RESTRICTED]
    if "solars" in data:
        amount = data["solars"]
        price = "d".join(map(str, amount)) if isinstance(amount, list) else str(amount)
        lines.append(f"{price} solars · {data['influence']}")
    return selected, Control("apply", "Apply grants", kind="commit"), [*step_notes(tx, character, row, selected), *lines]


def creation_steps(tx, character):
    if not active(tx, character):
        return ()
    rows = records(tx, character)
    order = []
    available = True
    for key, title in TITLES.items():
        row = rows.get(key)
        missing = ()
        if not row or not row["complete"]:
            need = "Choose a method"
            if row and key != "scores":
                need = progress(tx, character, row)[1].label
            elif key == "scores" and dice(tx, character, key):
                need = "Keep, arrange, reroll or buy"
            missing = (need,)
        elif key != "scores" and (problem := dependency(tx, character, row)):
            missing = (problem,)
        order.append(Step(key, title, summary(tx, character, key, row), missing, available))
        available = available and not missing
    order.extend(personal.order(tx, character, available))
    return tuple(order)


def state(tx, character):
    order = creation_steps(tx, character)
    if order:
        return c.Creation(tuple(s.key for s in order if not s.missing),
                          next((s.key for s in order if s.missing), "review"),
                          tuple(f"{s.title} · {m}" for s in order for m in s.missing), forms=())


def _panel(controls, *lines):
    return Panel(tuple(controls), c.Page("", (), tuple(lines), "", ()))


def last_scores(tx, character):
    count = len(content().characteristics)
    return [int(r["result"]) for r in dice(tx, character, "scores")[-count:]]


def assignment(rolled=()):
    from imbot.sheet import SCORE_BOUNDS
    ceiling = SCORE_BOUNDS.high - (0 if rolled else rules()["base"])
    return typed_box.Ordered(content().characteristics, ceiling, tuple(rolled))


def _numbers(label, rolled=()):
    spec = assignment(rolled)
    values = rolled or [0] * len(spec.names)
    text = typed_box.lines(zip(typed_box.display(spec.names).values(), values))
    return c.FormField("numbers", "", caption=render(label), maximum=limits.TEXT_INPUT,
                       required=True, paragraph=True, initial=text, ordered=spec)


def score_panel(tx, character):
    r = rules()
    stats = ", ".join(content().characteristics)
    rolled = last_scores(tx, character)
    again = len(dice(tx, character, "scores")) > len(rolled)
    lines = [stats, render("build_points", base=r["base"], pool=r["pool"], low=r["minimum"], high=r["maximum"])]
    buttons = []
    if rolled:
        scores = " ".join(map(str, rolled))
        lines.extend(("Roll · "+scores, render("build_reroll")))
        buttons.extend([Control("keep", f"Keep · {0 if again else r['keep']} XP", kind="commit"),
                        Control("arrange", f"Arrange · {0 if again else r['arrange']} XP",
                                (_numbers("build_assign", rolled),))])
    buttons.extend([Control("roll", "Reroll · 0 XP" if rolled else "Roll", kind="discard" if rolled else "step"),
                    Control("buy", "Point buy · 0 XP", (_numbers("build_add"),))])
    buttons.append(personal.suggestions(""))
    return _panel(buttons, *lines, render("build_public"))


def _select(tx, character, key, detail):
    table = content().creation[key+"s"]
    if key == "role":
        patron = detail == "patron"
        return _panel([menu("patron" if patron else "choose", "Patron’s choice" if patron else "Choose",
                            [(k, v["name"]) for k, v in table.items()])] +
                      ([] if patron else [Control("prelude", "No role · prelude"), Control("assigned", f"Patron decides · {rules()['patron']} XP", detail="patron")]),
                      PATRON if patron else render("build_role"))
    books = roll_options(tx, character, key)
    buttons = [Control("roll_"+name, f"Roll · {title} · {rules()[key]} XP", disabled=bool(
        [r for r in dice(tx, character, key) if r["label"].startswith("Roll ")])) for name, title in books.items()]
    public = render("build_public") if any(not b.disabled for b in buttons) else ""
    if key == "origin":
        for book, title in books.items():
            buttons.append(menu("choose_"+book, "Choose · "+title, [(v["id"], v["name"]) for v in origin_options(book)]))
    else:
        buttons.append(menu("choose", "Choose", [(k, v["name"]) for k, v in table.items()]))
    hint = ""
    if result := prior(tx, character, key):
        buttons.append(Control("reuse", "Use saved roll"))
        hint = f"Keep {table[result['result']]['name']} for {rules()[key]} XP or choose for 0 XP."
    return _panel(buttons, hint or render("build_chart"), public, VARIANT)


def random_choices(value):
    return next(r["choices"] for r in content().talents.random if value <= r["max"])


def bonuses(tx, character):
    """Core p. 74. Resolve duplicates and open choices at the table, with the final build in view."""
    sheet = talents.Sheet.read(tx, character)
    for roll in dice(tx, character, "bonus"):
        choices = random_choices(int(roll["dice"]))
        if not choices:
            continue
        key = choices[0]
        proposal = talents.prepare(sheet, key, source="random", creation_draw=True)
        if len(choices) > 1:
            yield None, roll["result"]+" · agree a legal choice with the GM and add it in Talents."
        elif any(t["entry"] == key for t in sheet.held):
            yield None, roll["result"]+" · choose an eligible replacement and add it in Talents."
        elif isinstance(proposal, str) or sheet.warnings(proposal) and not talents.effects(proposal).get("random_exception"):
            yield None, roll["result"]+" · settle details with the GM and add in Talents."
        else:
            sheet.held.append(proposal)
            yield key, roll["result"]+" · added when you continue."


def asks_reset(tx, n, step):
    if personal.pending(tx, n) or tx.execute("SELECT 1 FROM im_xp_active WHERE character_id=?", (n,)).fetchone():
        return True
    if step == "faction" and outfitting.bought(tx, n):
        return True
    removed = {t["entry"] for t in talents.rows(tx, n) if t["source"] == step}
    if not removed:
        return False
    rows = records(tx, n)
    for key in ORDER[ORDER.index(step)+1:]:
        if key not in rows:
            continue
        data = package(rows[key])
        for p in picks(tx, n, key):
            if p["kind"] in ("held", "talent"):
                if any(part.partition(":")[0] in removed for part in p["value"].split("+")):
                    return True
            if p["kind"] == "spec" and p["value"] in data.get("extra", ()) and data.get("unlock") in removed:
                return True
            if p["kind"] == "skill" and p["value"] == rules()["restricted"] and rules()["requires"] in removed:
                return True
    return False


def step_view(tx, character, key, detail):
    rows = records(tx, character)
    if key == "review":
        total = sum(r["xp"] for r in rows.values())
        order = creation_steps(tx, character)
        complete = all(not s.missing for s in order if s.key in ORDER)
        ready = all(not s.missing for s in order)
        blocked = personal.unsettled(tx, character)
        can_leave = complete and not personal.pending(tx, character) and not (blocked and personal.paid_advance(tx, character))
        controls = [Control("continue", render("build_editor"), disabled=not can_leave, kind="commit")]
        controls.append(Control("random", "Roll random talent", kind="plain",
                                disabled=not complete or bool(dice(tx, character, "bonus"))))
        notes = list(dict.fromkeys(reminders(tx, character, rows, review=True)))
        rolls = dice(tx, character)
        if len(rolls) > 16:
            notes.append(render("build_history"))
        notes.extend(show_roll(r, history=True) for r in rolls[-16:])
        if complete:
            notes.insert(0, personal.measurements(tx, character))
            notes.extend(note for _, note in bonuses(tx, character))
        panel = _panel(controls, f"Creation · {total} XP", *notes, render("build_continue"))
        return replace(panel, finish=Control("finish", "Finish", disabled=not ready or blocked))
    if key in personal.TITLES:
        return personal.panel(tx, character, key)
    if key == "scores" and detail == "ideas":
        return personal.suggestions(detail)
    row = rows.get(key)
    ask = bool(row) and asks_reset(tx, character, key)
    if row and row["complete"]:
        selected = picks(tx, character, key)
        controls = [Control("redo_grant", render("build_again"), confirm=ask, kind="discard")]
        if key != "scores" and row["method"] != "prelude":
            controls.append(Control("clear", render("build_reset_choice"), confirm=ask, kind="discard"))
        return _panel(controls, *step_notes(tx, character, row, selected),
                      *(describe(p) for p in selected), render("build_redo"),
                      render("build_reset") if len(controls) > 1 else "")
    if key == "scores":
        return score_panel(tx, character)
    if not row:
        return _select(tx, character, key, detail)
    selected, action, lines = progress(tx, character, row)
    can_reset = picks(tx, character, key) or key == "faction" and not row["method"].endswith("?")
    return _panel([action, Control("clear", render("build_reset_choice"), disabled=not can_reset, confirm=ask, kind="discard"),
                   Control("redo_grant", render("build_again"), confirm=ask, kind="discard")], *lines, *(describe(p) for p in selected),
                  render("build_redo"), render("build_reset"))
