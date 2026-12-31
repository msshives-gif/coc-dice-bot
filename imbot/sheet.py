"""Editable inputs, calculated scores and pages for an IM character."""
from __future__ import annotations

from dataclasses import replace
import json

from engine.table import audience, contracts as c
from engine.table.journal import Line
from engine.table.records import Need
from engine.text.i18n import render
from engine.text.post_text import escape_markdown

from imbot import cast, combatants, creation, gear_sheet, patrons, standing, standing_data, talent_sheet, talents, xp_sheet
from imbot import corruption
from imbot.content import content
from imbot.rules import Fate, advanced
from imbot.wounds import allowance, bonus, dying, initiative, maximum, untreated


POINTS = ("fate_total", "fate_now", "fate_extra")
DETAILS = ("name", "dominant_hand", "talents", "notes")
SPECIAL = ("skill", "specialisation", "subject", "advances")
COLUMNS = ("dominant_hand", "talents", "notes", *POINTS, "wounds", "solars", "sundries", "xp_earned", "xp_spent")
CRITICAL = ("cw_location", "cw_severity", "cw_treated", "cw_note")
CONDITION = ("cn_name", "cn_grade", "cn_source", "cn_until")
WOUNDS_PAGE = "wounds"
SPECIAL_PAGE = "special"


def sheet_storage():
    return (
        c.Storage("characters", "owner", ("name", "variant", "revision"), True, True),
        *(c.Storage(k, "character_id", tuple(v.split()), True, False) for k, v in creation.TABLES.items()),
        c.Storage("im_sheets", "character_id", ("finished", *COLUMNS), True, False),
        c.Storage("im_xp_log", "character_id", xp_sheet.LOG, True, False),
        c.Storage("im_characteristics", "character_id", ("short_name", "score"), True, False),
        c.Storage("im_skills", "character_id", ("name", "advances"), True, False),
        c.Storage("im_specialisations", "character_id", ("skill", "name", "subject", "advances"), True, True),
        c.Storage("im_critical_wounds", "character_id", ("location", "severity", "entry", "treated", "note"),
                  True, True),
        c.Storage("im_conditions", "character_id", ("name", "grade", "source", "until", "load"), True, True),
        c.Storage("im_corruption", "character_id", ("total", "due", "pending", "takings", "test_id"), True, False),
        c.Storage("im_afflictions", "character_id", ("kind", "name", "summary", "extra"), True, True),
        c.Storage("im_weapons", "character_id", ("entry", "name", "damage", "magazine", "loaded", "spares",
                                                 "ammunition", "traits", "qualities", "modifications", "powered"),
                  True, True),
        c.Storage("im_armour", "character_id", ("entry", "name", "armour", "traits", "qualities", "rend", "worn",
                                                "outer", "powered", "collapsed"), True, True),
        c.Storage("im_gear", "character_id", ("entry", "name", "quantity", "encumbrance", "worn"), True, True),
        c.Storage("im_standing_seed", "character_id", ("unresolved",), True, False),
        c.Storage("im_standing", "character_id", standing_data.COLUMNS, True, True),
        c.Storage("im_combatants", "character_id", combatants.FIELDS, True, False),
        c.Storage("im_card_scores", "character_id", ("subject", "score"), True, False),
        c.Storage("im_card_weapons", "character_id", ("weapon_id", "score"), True, False),
        c.Storage("im_card_magazines", "character_id", ("weapon_id", "capacity", "loaded", "manual"), True, False),
        c.Storage("im_talents", "character_id", talents.FIELDS, True, True),
    )


def scores(tx, character):
    return dict(tx.execute("SELECT short_name,score FROM im_characteristics WHERE character_id=?", (character,)))


def derived(tx, character):
    """Maximum Wounds, the Critical Wound allowance and Initiative from the current scores; a combatant card's are
    typed (W13, W27)."""
    found = combatants.card(tx, character)
    if found:
        return dict(maximum=found["maximum"], allowance=combatants.allowance(found), toughness=found["toughness"],
                    initiative=None)
    # G7 (pp. 140, 214): a switched-on powered suit's Strength counts, so its StrB raises Maximum Wounds. Wounds
    # taken stay as they are when it comes off: a sheet then above its maximum says so (wound_facts).
    stats, roles = gear_sheet.scores(tx, character), content().wound_scores
    score = {role: stats.get(short) for role, short in roles.items()}
    return dict(maximum=maximum(score["strength"], score["toughness"], score["willpower"]),
                allowance=allowance(score["toughness"]), toughness=bonus(score["toughness"]),
                initiative=initiative(score["perception"], score["agility"]))


def suit_change(tx, character, before, name, cause):
    """A change in the worn Strength bonus moves the maximum, never Wounds already taken (pp. 140, 214)."""
    if before is not None and (after := derived(tx, character)["maximum"]) != before:
        return [Line("suit_" + cause, before, after, name)]
    return []


def suit_text(line):
    return render("suit_max", old=line["old"], new=line["new"], name=escape_markdown(line["asked"]),
                  cause=render(line["key"]))


def _over_reason(tx, character, wounds, highest):
    """Only attribute an excess to the most recent maximum change. A score edit breaks that link."""
    rows = tx.execute("SELECT lines FROM events WHERE character_id=? AND "
                      "(lines LIKE '%suit_%' OR kind IN ('correct','xp_spend','xp_refund')) ORDER BY event_id DESC",
                      (character,))
    for raw, in rows:
        for line in reversed(json.loads(raw)):
            if line["key"].startswith("stat:") and line["key"][5:] in content().wound_scores.values():
                return ""
            if line["key"].startswith("suit_"):
                return suit_text(line) if line["old"] >= wounds > line["new"] == highest else ""
    return ""


def criticals(tx, character):
    return tx.execute("SELECT critical_id,location,severity,entry,treated,note FROM im_critical_wounds "
                      "WHERE character_id=? ORDER BY critical_id", (character,)).fetchall()


def conditions(tx, character):
    return tx.execute("SELECT condition_id,name,grade,source,until,load FROM im_conditions "
                      "WHERE character_id=? ORDER BY condition_id", (character,)).fetchall()


def untreated_count(tx, character):
    table = content().critical_wounds
    return untreated((table[entry]["needs_treatment"], treated)
                     for _, _, _, entry, treated, _ in criticals(tx, character))


def grade_label(name, grade):
    steps = content().conditions[name]["steps"]
    return steps[grade-1]["label"] if len(steps) > 1 else ""


def condition_label(name, grade):
    label = grade_label(name, grade)
    return f"{name} ({label})" if label else name


def missing_scores(tx, character, roles):
    """The names of the blank characteristics a wound value needs."""
    stats, where = scores(tx, character), content().wound_scores
    return ", ".join(content().characteristics[short] for short in dict.fromkeys(where[role] for role in roles)
                     if stats.get(short) is None)


FACTS = ("unknown_maximum", "over_maximum", "at_maximum", "unknown_allowance", "dying", "defeated")


def wound_facts(tx, character):
    """What the table must know about the sheet now (pp. 214–215, W29), as History lines.

    An event saves them, so a replay says the same. A page draws the current ones.
    """
    wounds, = tx.execute("SELECT wounds FROM im_sheets WHERE character_id=?", (character,)).fetchone()
    values, count = derived(tx, character), untreated_count(tx, character)
    highest, limit = values["maximum"], values["allowance"]
    facts = []
    if highest is None:
        if wounds:
            facts.append(Line("unknown_maximum", None,
                              missing_scores(tx, character, ("strength", "toughness", "willpower"))))
    elif wounds > highest:
        facts.append(Line("over_maximum", None, wounds, highest))
    elif wounds == highest:
        facts.append(Line("at_maximum", None, wounds, highest))
    found = combatants.card(tx, character)
    if found and combatants.defeat_by_count(found):
        # p. 317, W26: a Troop is defeated by any Critical Wound, an Elite by the second, treated or not.
        suffered = len(criticals(tx, character))
        if suffered > limit:
            facts.append(Line("defeated", None, suffered, limit))
    elif limit is None and count:
        facts.append(Line("unknown_allowance", None, count, missing_scores(tx, character, ("toughness",))))
    elif dying(count, limit):
        facts.append(Line("dying", None, count, limit))
    return wounds, values, count, tuple(facts)


def fact_text(key, new, asked):
    notes = content().wound_notes
    if key == "unknown_maximum":
        return render("wounds_unknown", which=escape_markdown(new))
    if key == "over_maximum":
        return render("wounds_over", wounds=new, maximum=asked)
    if key == "at_maximum":
        return render("wounds_at_maximum", note=notes["maximum"])
    if key == "defeated":
        return render("wounds_defeated", count=new, allowance=asked)
    if key == "unknown_allowance":
        return render("wounds_allowance_unknown_one" if new == 1 else "wounds_allowance_unknown", count=new,
                      which=escape_markdown(asked))
    return render("wounds_dying", count=new, allowance=asked, note=notes["dying"])


def stat_keys():
    return {"stat:"+short: name for short, name in content().characteristics.items()}


def skill_keys():
    return {"steps:"+name: name for name in content().skills}


def value_list():
    return (
        *(c.Definition(k, "text") for k in DETAILS),
        *(c.Definition(k, "counter") for k in POINTS),
        *(c.Definition(k, "text") for k in xp_sheet.FIELDS),
        *(c.Definition(k, "derived") for k in ("xp_earned", "xp_spent")),
        *(c.Definition(k, "stat") for k in stat_keys()),
        *(c.Definition(k, "skill") for k in skill_keys()),
        *(c.Definition("skill:"+k, "derived") for k in content().skills),
        *(c.Definition(k, "counter" if k == "advances" else "text", True) for k in SPECIAL),
        c.Definition("rating", "derived", many=True),
        c.Definition("wounds", "counter"),
        *(c.Definition(k, "counter" if k == "cw_severity" else "text", True) for k in CRITICAL),
        *(c.Definition(k, "text", True) for k in CONDITION),
        *(c.Definition(k, "text", True) for k in standing.FIELDS),
        *(c.Definition(k, "text", True) for k in corruption.FIELDS),
        *gear_sheet.definitions(),
        *(c.Definition(k, "text") for k in talent_sheet.FORM),
        c.Definition(xp_sheet.TALENT_FIELDS[0], "text"),
    )


def sheet_forms():
    forms = []

    def add_form(key, keys, hint=None, when="always"):
        fields = tuple(c.FormField(k, render("hint_"+(hint or k))) for k in keys)
        forms.append(c.Form(key, when, fields))

    add_form("details", DETAILS)
    for prefix, keys in (("scores", list(stat_keys())), ("skills", list(skill_keys()))):
        for start in range(0, len(keys), 5):
            add_form(prefix+str(start//5+1), keys[start:start+5], prefix)
    add_form("fate", POINTS)
    add_form("special", SPECIAL, when="section")
    add_form("wounds", ("wounds",))
    add_form("critical", CRITICAL, when="section")
    add_form("condition", CONDITION, when="section")
    add_form("standing", standing.FIELDS, when="section")
    add_form("affliction", corruption.FIELDS, when="section")
    gear_sheet.forms(add_form)
    add_form("take_talent", talent_sheet.FORM, when="section")
    add_form(xp_sheet.TALENT_FORM, xp_sheet.TALENT_FIELDS, when="section")  # a talent's choice before its price
    forms.append(xp_sheet.form())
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
        if key in (*DETAILS, *POINTS, *SPECIAL, "rating", "finished", "wounds", *CRITICAL, *CONDITION,
                   *standing.FIELDS, *corruption.FIELDS, *gear_sheet.ROW_KEYS, *gear_sheet.MONEY, *talent_sheet.FORM, xp_sheet.TALENT_FIELDS[0],
                   *xp_sheet.FIELDS, "xp_earned", "xp_spent"):
            return render("field_"+key)
    return None


def balance(tx, character):
    row = tx.execute("SELECT fate_total, fate_now, fate_extra FROM im_sheets WHERE character_id=?",
                     (character,)).fetchone()
    return Fate(*row) if row else None


def special_label(skill, name, subject):
    return f"{skill} ({name}" + (f" · {subject}" if subject else "") + ")"


SCORE_BOUNDS = c.Bounds(1, 100, (1, 60, "core p. 90"))


def read_values(tx, character, keys, viewer, place, purpose):
    row = tx.execute("SELECT name,revision,s.* FROM characters JOIN im_sheets s USING(character_id) "
                     "WHERE character_id=?", (character,)).fetchone()
    rev = row["revision"]
    items = []
    hints = {}  # one rendering per hint, not per value: a sheet has a value for every skill and piece of gear

    def put(key, now, *, low=None, high=None, blank=None, hint=None, number=None, parts=None, derived=False):
        if keys is not None and key not in keys:
            return
        ops = {}
        if purpose == "edit" and not derived:
            ops["set"] = SCORE_BOUNDS if key.startswith("stat:") else c.Bounds(low, high)
            if key != "name":
                ops["clear"] = c.Bounds()
            if low is not None:
                ops.update(add=ops["set"], subtract=ops["set"])
        hint = hint or key
        if not derived and hint not in hints:
            hints[hint] = render("hint_"+hint)
        empty = None if derived else c.Blank(blank, hints[hint])
        items.append(c.Value(key, now, None if derived else now, rev, number, empty,
                             parts or {}, high, low, ops))

    for k in DETAILS:
        put(k, row[k], blank="")
    for k in ("xp_earned", "xp_spent"):
        put(k, row[k], derived=True)
    if purpose == "edit":
        for key in corruption.FIELDS:
            put(key, None)
        for rid, kind, name, summary, _ in corruption.rows(tx, character):
            for key, value in zip(corruption.FIELDS, (render("corr_"+kind), name, summary)):
                put(key, value, number=rid)
        for k in xp_sheet.FIELDS:
            put(k, None)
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

    for key in SPECIAL:
        put(key, None)
    for rid, skill, name, subject, count in tx.execute(
            "SELECT specialisation_id,skill,name,subject,advances FROM im_specialisations "
            "WHERE character_id=? ORDER BY specialisation_id", (character,)):
        for k, value in zip(SPECIAL, (skill, name, subject, count)):
            put(k, value, number=rid, low=0 if k == "advances" else None,
                high=4 if k == "advances" else None)
        put("rating", advanced(values[skill], count), derived=True, number=rid,
            parts=dict(skill=skill, name=name, subject=subject, parent=values[skill], advances=count))

    put("wounds", row["wounds"], low=0, high=derived(tx, character)["maximum"], blank=0)
    for key in (*CRITICAL, *CONDITION):
        put(key, None)
    for rid, location, level, entry, treated, note in criticals(tx, character):
        for key, value in zip(CRITICAL, (location, level, render("answer_yes" if treated else "answer_no"), note)):
            put(key, value, number=rid, low=1 if key == "cw_severity" else None,
                parts=dict(entry=entry) if key == "cw_location" else None)
    for rid, name, grade, source, until, _ in conditions(tx, character):
        for key, value in zip(CONDITION, (name, grade_label(name, grade) or str(grade), source, until)):
            put(key, value, number=rid)
    gear_sheet.value_items(tx, character, rev, put)
    if purpose == "edit":
        if keys is None or set(keys).intersection(standing.FIELDS):
            standing.values(tx, character, put)
        for key in (*talent_sheet.FORM, xp_sheet.TALENT_FIELDS[0]):
            put(key, None)
    return c.Values(rev, tuple(items))


def creation_state(tx, character):
    if guided := creation.state(tx, character):
        return guided
    problem = creation.draft_problem(tx, character)
    notes = ()
    if problem:
        notes = (creation.stopped(tx, character, problem),)
    if combatants.card(tx, character):  # a card is made whole by /combatant; on its page only its sections' forms
        return c.Creation(("entry",), None, notes=notes, forms=("critical", "condition"))
    finished, = tx.execute("SELECT finished FROM im_sheets WHERE character_id=?", (character,)).fetchone()
    scores = dict(tx.execute("SELECT short_name,score FROM im_characteristics WHERE character_id=?", (character,)))
    missing = len(content().characteristics) - len(scores)
    high = [short for short in content().characteristics if scores.get(short, 0) > 60]  # p. 90
    if high:
        notes += (render("sheet_high", fields=", ".join(high)),)
    if finished:
        return c.Creation(("entry",), None, notes=notes)
    need = Need(("blanks",), render("sheet_finish", count=missing), {"count": missing}) if missing else None
    return c.Creation((), "entry", notes=notes, need=need)


def report_resources(tx, character, viewer):
    values = read_values(tx, character, POINTS, viewer, "private", "show")
    wounds, _, _, _ = wound_facts(tx, character)
    return {"wounds": wounds, **{v.key: v.now for v in values.items if v.key in POINTS}}


def sheet_view(tx, character, page, viewer, place):
    reading = getattr(viewer, "access", None) == audience.VIEW
    found = combatants.card(tx, character)
    if found:
        return card_view(tx, character, page, found, reading=reading)
    items = read_values(tx, character, None, viewer, place, "show").items
    fields = {v.key: v.now for v in items if v.row is None}
    scores, skills, special = [], [], []
    paid = {key for key, in tx.execute("SELECT target FROM im_advances WHERE character_id=? AND target LIKE 'spec:%'",
                                       (character,))} if page == SPECIAL_PAGE else set()
    for item in items:
        shown = "—" if item.now is None else str(item.now)
        p = item.parts
        if item.key.startswith("stat:"):
            scores.append((stat_keys()[item.key], shown))
        elif item.key.startswith("skill:"):
            skills.append((item.key[6:], render("sheet_score", value=shown, stat=p["characteristic"],
                                               base=p["score"] or "—", steps=p["advances"])))
        elif page == SPECIAL_PAGE and item.key == "rating":
            label = special_label(p["skill"], p["name"], p["subject"])
            locked = xp_sheet.special_key(p["skill"], p["name"], p["subject"]) in paid
            line = render("sheet_score", value=shown, stat=p["skill"], base=p["parent"] or "—", steps=p["advances"])
            special.append(c.Row(item.row, escape_markdown(label), line + (render("xp_locked") if locked else ""),
                                 greyed=("remove",) if locked else ()))
    sections = {"": [(render("field_"+k), escape_markdown(str(fields[k])) or "—")
                     for k in (*POINTS, "dominant_hand")] + scores}
    for i in range(0, len(skills), 10):
        sections["skills"+str(i//10)] = skills[i:i+10]
    sections[SPECIAL_PAGE] = []  # one page, with a section of every specialisation
    reminders = [(render("form_fate"), t) for t in content().reminders]
    for i in range(0, len(reminders), 5):
        sections["reminders"+str(i//5)] = reminders[i:i+5]
    sections["details"] = [(render("sheet_talent_notes"), escape_markdown(fields["talents"]) or "—"),
                           (render("field_notes"), escape_markdown(fields["notes"]) or "—")]
    if reading:
        sections["details"] = []
    if page == "details":
        sections[page].extend(creation.details(tx, character))
    sections[WOUNDS_PAGE] = []
    for key in gear_sheet.PAGES:  # after the earlier pages, so their positions stay as they were
        sections[key] = []
    sections["talents"] = []
    pages = tuple(sections)
    title = render("sheet_title", name=escape_markdown(fields["name"]), id=character)
    footer = f"{pages.index(page)+1}/{len(pages)}"
    if page == WOUNDS_PAGE:
        return wounds_page(tx, character, title, footer, pages, reading=reading)
    if page == xp_sheet.PAGE:
        details = xp_sheet.page(tx, character, title, tuple(sections[page]), footer, pages, reading=reading)
        lines, groups = standing.section(tx, character)
        return replace(details, lines=details.lines + lines, sections=details.sections + groups)
    if page == "talents":
        return talent_sheet.page(tx, character, title, footer, pages, "" if reading else fields["talents"])
    if page in gear_sheet.PAGES:
        return gear_sheet.page(tx, character, page, title, footer, pages, reading=reading)
    if page == SPECIAL_PAGE:
        editable = tuple(row.id for row in special if not row.greyed)
        section = c.Section("special", render("special_title"), tuple(special), "special", render("special_none"),
                            render("special_add"), render("row_remove"), editable=editable)
        return c.Page(title, (), (), footer, pages, (section,))
    if not page:
        link = patrons.sheet_link(tx, character, getattr(viewer, "channel", None), public=place != "private")
        if link:
            sections[page].append((render("patron_sheet_name"), link[2]))
    if not page and not reading and place == "private":
        lines, log = cast.log(tx, character, title)
        return c.Page(title, tuple(sections[page]), lines, footer, pages, log)
    return c.Page(title, tuple(sections[page]), (), footer, pages)


def card_view(tx, character, page, found, *, reading=False):
    """A combatant card: its typed values, then the Wounds page it shares with sheets."""
    name, = tx.execute("SELECT name FROM characters WHERE character_id=?", (character,)).fetchone()
    title = render("card_title", name=escape_markdown(name), id=character)
    pages = ("", WOUNDS_PAGE)
    footer = f"{pages.index(page)+1}/{len(pages)}"
    if page == WOUNDS_PAGE:
        return wounds_page(tx, character, title, footer, pages, reading=reading)
    wounds, = tx.execute("SELECT wounds FROM im_sheets WHERE character_id=?", (character,)).fetchone()
    hints = () if reading else (render("card_edit_hint", id=character),)
    if found["melee"] and found["damage"] is None:
        hints += (render("card_no_weapon"),)
    if not reading and tx.execute("SELECT 1 FROM im_card_scores WHERE character_id=? UNION ALL "
                                  "SELECT 1 FROM im_card_weapons WHERE character_id=?", (character, character)).fetchone():
        hints += (render("npc_list", id=character),)
    latest, log = ((), ()) if reading else cast.log(tx, character, title)
    return c.Page(title, combatants.fields(found, wounds), hints + latest, footer, pages, log)


def _shown(value):
    return "—" if value is None else str(value)


def critical_row(row, *, reading=False):
    rid, location, level, entry, treated, note = row
    found = content().critical_wounds[entry]
    states, actions, detail = [], (), [escape_markdown(found["effects"])]
    if found["deadly"]:
        states.append(render("critical_deadly", note=content().wound_notes["deadly"]))
    if found["needs_treatment"] and treated:
        states.append(render("critical_treated"))
        actions = (("untreat", render("critical_untreat")),)
    elif found["needs_treatment"]:
        states.append(render("critical_untreated", treatment=escape_markdown(found["treatment"])))
        if found["further"]:
            states.append(escape_markdown(found["further"]))
        detail.append(content().wound_notes["treatment"])
        actions = (("treat", render("critical_treat")),)
    elif not found["deadly"]:
        states.append(render("critical_no_treatment"))
    label = render("critical_label", location=escape_markdown(location), name=escape_markdown(found["name"]),
                   severity=level)
    if note and not reading:
        states.append(escape_markdown(note))
    return c.Row(rid, label, " · ".join(states), actions, tuple(detail))


def condition_row(row):
    rid, name, grade, source, until, held = row
    found = content().conditions[name]
    parts = [escape_markdown(found["steps"][grade-1]["effect"])]
    if source:
        parts.append(render("condition_from", source=escape_markdown(source)))
    if held:
        parts.append(render("condition_from_load"))
    parts.append(render("condition_until", until=escape_markdown(until or found["until"])))
    # A condition always has Gain again; at its top step there is no further step, so it is shown greyed (W25).
    actions = (("gain", render("condition_gain")),)
    greyed = ("gain",) if grade >= len(found["steps"]) else ()
    detail = [render("condition_ending", removal=escape_markdown(found["removal"]))]
    if found["at_maximum"]:
        detail.append(escape_markdown(found["at_maximum"]))
    return c.Row(rid, escape_markdown(condition_label(name, grade)), " · ".join(parts), actions, tuple(detail),
                 greyed=greyed)


def wounds_page(tx, character, title, footer, pages, *, reading=False):
    wounds, values, count, facts = wound_facts(tx, character)
    lines = tuple(fact_text(fact.key, fact.new, fact.asked) for fact in facts)
    if any(f.key == "over_maximum" for f in facts):
        if reason := _over_reason(tx, character, wounds, values["maximum"]):
            lines = tuple(render("wounds_over_suit", wounds=wounds, maximum=values["maximum"], reason=reason)
                          if fact.key == "over_maximum" else line for fact, line in zip(facts, lines))
    if content().effects or content().care:
        from imbot import care, effects  # follow-ups read these sheet functions
        if content().care:
            lines += (render("care_repeat"),)
            lines += tuple(care.limit_text(tx, character))
            if not values["toughness"]:
                lines += (render("care_blank"),)
        for source, row, label, until, rules in effects.sources(tx, character):
            for i, rule in enumerate(rules):
                if rule["op"] in effects.DUE:
                    text = effects.effect(rule) if care.current(tx, character, (source, row, i)) else render(
                        "state_stopped" if rule.get("stop") else "state_resolved")
                    lines += (render("state_line", name=escape_markdown(label), effect=text),)
    toughness = content().characteristics[content().wound_scores["toughness"]]
    extra, suit = gear_sheet.strength_bonus(tx, character)
    shown = render("wounds_of", wounds=wounds, maximum=_shown(values["maximum"]))
    if extra and values["maximum"] is not None:
        shown += render("wounds_suit", name=escape_markdown(suit), strength=extra)
    fields = ((render("field_wounds"), shown),
              (render("wounds_allowance"), render("wounds_untreated", count=count,
                                                   allowance=_shown(values["allowance"]))),
              (render("wounds_bonus", name=escape_markdown(toughness)), _shown(values["toughness"])),
              (render("wounds_initiative"), _shown(values["initiative"])))
    sections = (
        c.Section("critical", render("critical_title"), tuple(critical_row(r, reading=reading) for r in criticals(tx, character)),
                  "critical", render("critical_none"), render("critical_add"), render("row_remove")),
        c.Section("conditions", render("condition_title"), tuple(map(condition_row, conditions(tx, character))),
                  "condition", render("condition_none"), render("condition_add"), render("row_remove")),
    )
    if not combatants.card(tx, character):
        track = corruption.read(tx, character)
        fields += ((render("corr_title"), track.line()),)
        lines += (*track.counts(), *track.status(), render("corr_manual"))
        sections += (corruption.section(track),)
    return c.Page(title, fields, lines, footer, pages, sections)


restore_screen = c.indexed_screen


def special_receipt(tx, owner, changes, output):
    removed = {item["row"] for item in changes if item["key"] == "skill" and item["new"] is None}
    for row_id in removed:
        output.append(render("sheet_removed", row=row_id))
    added = {item["row"]: item for item in changes if item["key"] == "skill" and item["old"] is None and item["new"]}
    for row_id in added:
        new = {item["key"]: item["new"] for item in changes if item["row"] == row_id}
        output.append(render("sheet_added", row=row_id, advances=new.get("advances") or 0, name=escape_markdown(
            special_label(new["skill"], new.get("specialisation") or "", new.get("subject") or ""))))
    changes = [item for item in changes if item["row"] not in removed]
    edited = {item["row"] for item in changes if item["key"] in SPECIAL and item["row"] and item["row"] not in added}
    for row_id in edited:  # an edit of a specialisation reads as one sentence, as an addition does
        saved = tx.execute("SELECT skill,name,subject FROM im_specialisations WHERE character_id=? AND "
                           "specialisation_id=?", (owner, row_id)).fetchone()
        parts = [render("sheet_special_change", field=render("field_" + item["key"]),
                        old=escape_markdown(str(item["old"] if item["old"] not in (None, "") else "—")),
                        new=escape_markdown(str(item["new"] if item["new"] not in (None, "") else "—")))
                 for item in changes if item["row"] == row_id and item["key"] in SPECIAL]
        if saved:
            output.append(render("sheet_special_changed", row=row_id, name=escape_markdown(special_label(*saved)),
                                 changes=", ".join(parts)))
    changes = [item for item in changes if item["row"] not in edited or item["key"] not in SPECIAL]
    return changes, added
