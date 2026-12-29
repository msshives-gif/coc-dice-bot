"""A typed draft doubles as its review page. The shared editor owns every control."""
from engine.table import contracts as c, results, signed
from engine.table.records import Need
from engine.text.i18n import render
from engine.text.post_text import escape_lines, escape_typed

from eotebot.content import content


TEXT = dict(name=70, species=50, career=50, specialisations=100, notes=300)
TRACKS = ("wound_threshold", "wounds", "strain_threshold", "strain")
PROTECTION = ("soak_extra", "ranged", "melee")
COLUMNS = ("finished", "species", "career", "specialisations", *TRACKS, *PROTECTION, "notes")
SKILL = ("rank", "career_skill")
LIMIT = 999_999_999


def sheet_storage():
    return (
        c.Storage("characters", "owner", ("name", "variant", "revision"), True, True),
        c.Storage("eote_sheets", "character_id", COLUMNS, True, False),
        c.Storage("eote_scores", "character_id", ("code", "score"), True, False),
        c.Storage("eote_skills", "character_id", ("code", *SKILL), True, True),
    )


def sheet(tx, character):
    return dict(tx.execute("SELECT owner, name, revision, s.* FROM characters JOIN eote_sheets s USING(character_id) "
                           "WHERE character_id=?", (character,)).fetchone())


def scores(tx, character):
    return dict(tx.execute("SELECT code, score FROM eote_scores WHERE character_id=?", (character,)))


def skills(tx, character):
    return {row["code"]: dict(row) for row in tx.execute(
        "SELECT * FROM eote_skills WHERE character_id=? ORDER BY skill_id", (character,))}


def forms():
    stats = tuple("score:" + key for key in content().characteristics)
    return {"details": tuple(TEXT), "first": stats[:3], "second": stats[3:], "tracks": TRACKS,
            "protection": PROTECTION, "skill": SKILL}


def value_list():
    return tuple(c.Definition(key, "text" if key in TEXT else "stat" if key.startswith("score:") else "counter",
                              many=key in SKILL) for group in forms().values() for key in group)


def bounds(key):
    if key.startswith("score:"):
        return c.Bounds(1, 6)
    if key in ("melee", "ranged"):
        return c.Bounds(0, 4)
    if key in SKILL:
        return c.Bounds(0, 5 if key == "rank" else 1)
    if key == "wounds":
        return c.Bounds(0, LIMIT * 2)
    return c.Bounds(int(key.endswith("_threshold")), LIMIT)


def field(key):
    if key in TEXT:
        hint = render("hint_notes" if key == "notes" else "hint_text")
    elif key == "career_skill":
        hint = render("hint_flag")
    elif key == "wounds":
        hint = render("hint_wounds")
    else:
        limits = bounds(key)
        hint = render("hint_number", low=limits.low, high=limits.high)
    return c.FormField(key, hint, required=key not in ("notes", "specialisations"),
                       paragraph=key == "notes", maximum=TEXT.get(key, 10))


def sheet_forms():
    return tuple(c.Form(key, "section" if key == "skill" else "always", tuple(map(field, group)))
                 for key, group in forms().items())


def label(key):
    if key.startswith("score:"):
        return content().characteristics[key[6:]]
    return render("field_" + key)


def name_of(tx, kind, key, owner, viewer, place):
    if kind == "form":
        return render("form_" + key)
    if kind == "value":
        return label(key)


def read_values(tx, character, keys, viewer, place, purpose):
    row = sheet(tx, character)
    numbers = scores(tx, character)
    trained = skills(tx, character)
    values = []
    for definition in value_list():
        key = definition.key
        if keys is not None and key not in keys:
            continue
        ops = {}
        if purpose == "edit":
            ops = {"set": bounds(key)} if key not in TEXT else {"set": c.Bounds(), "clear": c.Bounds()}
        if key in SKILL:
            for skill in trained.values():
                values.append(c.Value(key, skill[key], skill[key], row["revision"], row=skill["skill_id"], ops=ops))
        else:
            value = numbers.get(key[6:]) if key.startswith("score:") else row[key]
            values.append(c.Value(key, value, value, row["revision"], ops=ops))
    return c.Values(row["revision"], tuple(values))


def missing(row, numbers):
    return [label(k) for k in ("species", "career", "wound_threshold", "strain_threshold") if not row[k]] + [
        name for k, name in content().characteristics.items() if k not in numbers]


def creation_state(tx, character):
    row = sheet(tx, character)
    if row["finished"]:
        return c.Creation(("entry",), None)
    absent = missing(row, scores(tx, character))
    if absent:
        return c.Creation((), "entry", notes=(render("sheet_missing", fields=", ".join(absent)),))
    need = Need(("review",), render("sheet_confirm", name=escape_typed(row["name"])),
                {"revision": row["revision"]})
    return c.Creation(("entry",), "review", notes=(render("sheet_review"),), need=need)


def warnings(row, tracks=("wound", "strain")):
    # Core pp. 215–216. The conflicting recovery wording concerns wounds.
    for key in tracks:
        threshold = row[key + "_threshold"]
        current = row["wounds" if key == "wound" else "strain"]
        if threshold is not None and current >= threshold:
            yield render("sheet_" + key + ("_over" if current > threshold else "_equal"))


def skill_line(skill):
    return render("sheet_skill", name=content().skills[skill["code"]]["label"], rank=skill["rank"],
                  flag=render("sheet_career" if skill["career_skill"] else "sheet_other"))


def visible(tx, character, viewer, place, row):
    for item in read_values(tx, character, None, viewer, place, "show").items:
        if item.row is not None or (item.key == "notes" and (place != "private" or viewer.user != row["owner"])):
            continue
        yield item


def visible_strain(tx, n, viewer):
    # Concealed checks currently leave the track alone. Guard the provenance as well.
    tests = tx.execute("""
        SELECT DISTINCT json_extract(d.value,'$.id')
        FROM events e, json_each(e.reads) d
        WHERE e.character_id=? AND e.kind='fear_strain' AND json_extract(d.value,'$.kind')='test'
    """, (n,))
    return all(results.readable(tx, test, viewer.user, "private") for test, in tests)


def report_resources(tx, character, viewer):
    items = visible(tx, character, viewer, "private", sheet(tx, character))
    return {v.key: v.now for v in items if v.key in TRACKS
            and (v.key != "strain" or visible_strain(tx, character, viewer))}


def sheet_view(tx, character, page, viewer, place):
    row = sheet(tx, character)
    data = content()
    numbers = scores(tx, character)
    trained = skills(tx, character)
    fields = []
    for item in visible(tx, character, viewer, place, row):
        if item.key == "name":
            continue
        escape = escape_lines if item.key == "notes" else escape_typed
        shown = escape(str(item.now)) if item.now not in ("", None) else "—"
        fields.append((label(item.key), shown))
    lines = []
    if data.soak in numbers:
        base = numbers[data.soak]
        lines.append(render("sheet_soak", name=data.characteristics[data.soak], base=base,
                            extra=row["soak_extra"], total=base + row["soak_extra"]))
    lines.extend(warnings(row))
    skills_title = render("sheet_skills")
    section = c.Section("skills", skills_title, tuple(
        c.Row(skill["skill_id"], data.skills[key]["label"], skill_line(skill))
        for key, skill in trained.items()), form="skill", heading=skills_title, pick="skills",
        pick_label=render("sheet_choose"), intro=render("sheet_how"), empty=render("sheet_empty"),
        remove=render("sheet_remove"), full=render("sheet_full") if len(trained) == len(data.skills) else "")
    lines.append(render("sheet_count", n=len(trained)))
    state = render("sheet_ready" if row["finished"] else "sheet_draft")
    title = f'#{character} · {escape_typed(row["name"])} · {state}'
    return c.Page(title, tuple(fields), tuple(lines), "", ("",), (section, *signed.log(
        tx, character, "cast_signature", "log", "cast_log")))


def describe(row):
    return f'{row["type"]} · {content().characteristics[row["characteristic"]]}'


def pick_list(tx, key, character, viewer):
    taken = skills(tx, character)
    return c.Picks(tuple(c.Entry(code, row["label"], describe(row), words=code,
                                 disabled=render("sheet_known") if code in taken else "")
                         for code, row in content().skills.items()),
                   title=render("sheet_skills"), note=render("sheet_how"))


def pick_card(tx, key, entry, character, viewer):
    if key == "skills" and entry in content().skills:
        return describe(content().skills[entry]), render("sheet_how")
