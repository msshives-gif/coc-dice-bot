"""Editable inputs, calculated scores and pages for an IM character."""
from __future__ import annotations

from engine.table import contracts as c
from engine.table.records import Need
from engine.text.i18n import render
from engine.text.post_text import escape_markdown

from imbot.content import content
from imbot.rules import Fate, advanced


POINTS = ("fate_total", "fate_now", "fate_extra")
DETAILS = ("name", "dominant_hand", "talents", "notes")
SPECIAL = ("skill", "specialisation", "subject", "advances")
ENTRY = ("row_id", *SPECIAL)
COLUMNS = ("dominant_hand", "talents", "notes", *POINTS)


def sheet_storage():
    return (
        c.Storage("characters", "owner", ("name", "variant", "revision"), True, True),
        c.Storage("im_sheets", "character_id", ("finished", *COLUMNS), True, False),
        c.Storage("im_characteristics", "character_id", ("short_name", "score"), True, False),
        c.Storage("im_skills", "character_id", ("name", "advances"), True, False),
        c.Storage("im_specialisations", "character_id", ("skill", "name", "subject", "advances"), True, True),
    )


def stat_keys():
    return {"stat:"+short: name for short, name in content().characteristics.items()}


def skill_keys():
    return {"steps:"+name: name for name in content().skills}


def value_list():
    return (
        *(c.Definition(k, "text") for k in DETAILS),
        *(c.Definition(k, "counter") for k in POINTS),
        *(c.Definition(k, "stat") for k in stat_keys()),
        *(c.Definition(k, "skill") for k in skill_keys()),
        *(c.Definition("skill:"+k, "derived") for k in content().skills),
        *(c.Definition(k, "counter" if k in ("advances", "row_id") else "text", k in SPECIAL)
          for k in ENTRY),
        c.Definition("rating", "derived", many=True),
        c.Definition("remove_id", "counter"),
    )


def sheet_forms():
    forms = []

    def add_form(key, keys, hint=None):
        fields = tuple(c.FormField(k, render("hint_"+(hint or k))) for k in keys)
        forms.append(c.Form(key, "always", fields))

    add_form("details", DETAILS)
    for prefix, keys in (("scores", list(stat_keys())), ("skills", list(skill_keys()))):
        for start in range(0, len(keys), 5):
            add_form(prefix+str(start//5+1), keys[start:start+5], prefix)
    add_form("fate", POINTS)
    # The shared form list is static. Blank inputs address a new row unless an ID is supplied.
    add_form("special", ENTRY)
    add_form("remove", ("remove_id",))
    return tuple(forms)


def name_of(tx, kind, key, owner, viewer, place):
    if kind == "form":
        for form in sheet_forms():
            if key == form.key:
                if key.startswith(("scores", "skills")):
                    first = form.fields[0].key
                    prefix = key.rstrip("0123456789")
                    return render("form_"+prefix, n=key[len(prefix):],
                                  first=(stat_keys() | skill_keys())[first])
                return render("form_"+key)
    if kind == "value":
        label = (stat_keys() | skill_keys()).get(key)
        if label:
            return label
        if key.startswith("skill:") and key[6:] in content().skills:
            return key[6:]
        if key in (*DETAILS, *POINTS, *ENTRY, "remove_id", "rating", "finished"):
            return render("field_"+key)
    return None


def balance(tx, character):
    row = tx.execute("SELECT fate_total, fate_now, fate_extra FROM im_sheets WHERE character_id=?",
                     (character,)).fetchone()
    return Fate(*row) if row else None


def special_label(skill, name, subject):
    return f"{skill} ({name}" + (f" · {subject}" if subject else "") + ")"


def read_values(tx, character, keys, viewer, place, purpose):
    row = tx.execute("SELECT name,revision,s.* FROM characters JOIN im_sheets s USING(character_id) "
                     "WHERE character_id=?", (character,)).fetchone()
    rev = row["revision"]
    items = []

    def put(key, now, *, low=None, high=None, blank=None, hint=None, number=None, parts=None, derived=False):
        if keys is not None and key not in keys:
            return
        ops = {}
        if purpose == "edit" and not derived:
            ops["set"] = c.Bounds(low, high)
            if key != "name":
                ops["clear"] = c.Bounds()
            if low is not None:
                ops.update(add=c.Bounds(low, high), subtract=c.Bounds(low, high))
        empty = None if derived else c.Blank(blank, render("hint_"+(hint or key)))
        items.append(c.Value(key, now, None if derived else now, rev, number, empty,
                             parts or {}, high, low, ops))

    for k in DETAILS:
        put(k, row[k], blank="")
    for k in POINTS:
        put(k, row[k], low=0, high=row["fate_total"] if k == "fate_now" else None, blank=0)
    stats = dict(tx.execute("SELECT short_name,score FROM im_characteristics WHERE character_id=?", (character,)))
    counts = dict(tx.execute("SELECT name,advances FROM im_skills WHERE character_id=?", (character,)))
    for short in content().characteristics:
        put("stat:"+short, stats.get(short), low=1, high=100, hint="scores")
    values = {}
    for name, skill in content().skills.items():
        stat = skill["characteristic"]
        count = counts.get(name, 0)
        put("steps:"+name, count, low=0, high=4, blank=0, hint="skills")
        values[name] = advanced(stats.get(stat), count)
        put("skill:"+name, values[name], derived=True,
            parts=dict(characteristic=stat, score=stats.get(stat), advances=count))

    for key in (*ENTRY, "remove_id"):
        put(key, None)
    for rid, skill, name, subject, count in tx.execute(
            "SELECT specialisation_id,skill,name,subject,advances FROM im_specialisations "
            "WHERE character_id=? ORDER BY specialisation_id", (character,)):
        for k, value in zip(SPECIAL, (skill, name, subject, count)):
            put(k, value, number=rid, low=0 if k == "advances" else None,
                high=4 if k == "advances" else None)
        put("rating", advanced(values[skill], count), derived=True, number=rid,
            parts=dict(skill=skill, name=name, subject=subject, parent=values[skill], advances=count))
    return c.Values(rev, tuple(items))


def creation_state(tx, character):
    finished, = tx.execute("SELECT finished FROM im_sheets WHERE character_id=?", (character,)).fetchone()
    scores = dict(tx.execute("SELECT short_name,score FROM im_characteristics WHERE character_id=?", (character,)))
    missing = len(content().characteristics) - len(scores)
    high = [short for short in content().characteristics if scores.get(short, 0) > 60]  # p. 90
    notes = (render("sheet_high", fields=", ".join(high)),) if high else ()
    if finished:
        return c.Creation(("entry",), None, notes=notes)
    need = Need(("blanks",), render("sheet_finish", count=missing), {"count": missing}) if missing else None
    return c.Creation((), "entry", notes=notes, need=need)


def sheet_view(tx, character, page, viewer, place):
    items = read_values(tx, character, None, viewer, place, "show").items
    fields = {v.key: v.now for v in items if v.row is None}
    scores, skills, special = [], [], []
    for item in items:
        shown = "—" if item.now is None else str(item.now)
        p = item.parts
        if item.key.startswith("stat:"):
            scores.append((stat_keys()[item.key], shown))
        elif item.key.startswith("skill:"):
            skills.append((item.key[6:], render("sheet_score", value=shown, stat=p["characteristic"],
                                               base=p["score"] or "—", steps=p["advances"])))
        elif item.key == "rating":
            label = special_label(p["skill"], p["name"], p["subject"])
            special.append((f"#{item.row} {escape_markdown(label)}",
                            render("sheet_score", value=shown, stat=p["skill"],
                                   base=p["parent"] or "—", steps=p["advances"])))
    sections = {"": [(render("field_"+k), escape_markdown(str(fields[k])) or "—")
                     for k in (*POINTS, "dominant_hand")] + scores}
    for prefix, rows, size in (("skills", skills, 10), ("special", special, 6),
                               ("reminders", [(render("form_fate"), t) for t in content().reminders], 5)):
        for i in range(0, len(rows), size):
            sections[prefix+str(i//size)] = rows[i:i+size]
    sections["details"] = [(render("field_"+k), escape_markdown(fields[k]) or "—") for k in ("talents", "notes")]
    pages = tuple(sections)
    title = render("sheet_title", name=escape_markdown(fields["name"]), id=character)
    footer = f"{pages.index(page)+1}/{len(pages)}"
    return c.Page(title, tuple(sections[page]), (), footer, pages)


def restore_screen(tx, key, hint, viewer, place):
    if key in ("page", "edit", "form", "list") and hint.isdecimal() and len(hint) <= 8:
        return c.Screen(key, {"index": int(hint)})
    return None
