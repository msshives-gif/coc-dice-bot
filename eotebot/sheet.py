"""A typed draft doubles as its review page. The shared editor owns every control."""
from engine.table import contracts as c, results, signed
from engine.table.records import Need
from engine.text.i18n import render
from engine.text.post_text import escape_lines, escape_typed

from eotebot import foundation, gear, minions, sheet_rows, weapons
from eotebot.content import content


TEXT = dict(name=70, species=50, career=50, specialisations=100, notes=300)
TRACKS = ("wound_threshold", "wounds", "strain_threshold", "strain")
PROTECTION = ("soak_extra", "ranged", "melee")
COLUMNS = ("finished", "species", "career", "specialisations", *TRACKS, *PROTECTION, "notes")
FUNDS = ("earned", "experience", "credits")
STORED = (*COLUMNS, *FUNDS, "members", "stims", "patches")
GROUP = ("members", "share", "wounds")
SKILL = ("rank", "career_skill")
LIMIT = 999_999_999


def sheet_storage():
    return (
        *sheet_rows.storage(),
        c.Storage("eote_creation", "character_id", ("revision", "version", "answers", "stage"), False, False),
        c.Storage("characters", "owner", ("name", "variant", "revision"), True, True),
        c.Storage("eote_sheets", "character_id", STORED, True, False),
        c.Storage("eote_scores", "character_id", ("code", "score"), True, False),
        c.Storage("eote_skills", "character_id", ("code", *SKILL), True, True),
    )


def sheet(tx, character):
    return dict(tx.execute("SELECT owner, name, revision, variant, s.* FROM characters JOIN eote_sheets s USING(character_id) "
                           "WHERE character_id=?", (character,)).fetchone())


def scores(tx, character):
    return dict(tx.execute("SELECT code, score FROM eote_scores WHERE character_id=?", (character,)))


def skills(tx, character):
    return {row["code"]: dict(row) for row in tx.execute(
        "SELECT * FROM eote_skills WHERE character_id=? ORDER BY skill_id", (character,))}


def rank(tx, n, key):
    if key not in (trained := skills(tx, n)):
        return 0
    row = sheet(tx, n)
    return max(0, minions.standing(row) - 1) if row["variant"] == "minion" else trained[key]["rank"]


def score_box():
    keys = tuple("score:" + key for key in content().characteristics)
    return c.Combined("scores", {"first": keys[:3], "second": keys[3:]})


def forms():
    return {"details": tuple(TEXT), "scores": score_box().keys, "tracks": TRACKS,
            "protection": PROTECTION, "skill": SKILL, "funds": FUNDS}


def value_list():
    return (c.Definition("members", "counter"), c.Definition("share", "counter")) + tuple(
        c.Definition(key, "text", many=True) for key in (*weapons.FIELDS, *gear.FIELDS)) + tuple(c.Definition(key, "text" if key in TEXT else "stat" if key.startswith("score:") else "counter",
                              many=key in SKILL) for group in forms().values() for key in group)


def bounds(key, *, creating=False):
    if key == "members":
        return c.Bounds(1, 99)
    if key == "share":
        return c.Bounds(1, LIMIT // 99)
    if key.startswith("score:"):
        return c.Bounds(1, 6, (1, 5, "p. 30") if creating else None)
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
    elif key in GROUP[:2] or bounds(key).high == LIMIT:
        hint = render("hint_positive" if bounds(key).low else "hint_nonnegative")
    elif key == "wounds":
        hint = render("hint_wounds")
    else:
        limits = bounds(key)
        hint = render("hint_number", low=limits.low, high=limits.high)
    return c.FormField(key, hint, required=key not in ("notes", "specialisations", "species", "career"),
                       paragraph=key == "notes", maximum=TEXT.get(key, 10))


def sheet_forms():
    extra = (weapons.form(), c.Form("rival", "always", tuple(map(field, TRACKS[:2])))) if content().combat else ()
    if content().recovery:
        extra += (c.Form("minion", "always", tuple(map(field, GROUP))),)
    if content().gear:
        extra += (gear.form(),)
    return extra + tuple(score_box().form() if key == "scores"
                 else c.Form(key, "section" if key == "skill" else "always", tuple(map(field, group)))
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
    guided = purpose == "edit" and not row["finished"] and (foundation.draft(tx, character) or {}).get("applied")
    numbers = scores(tx, character)
    trained = skills(tx, character)
    values = list(weapons.values(tx, character, row["revision"], keys, purpose))
    if row["variant"] == "eote":
        values.extend(gear.values(tx, character, row["revision"], keys, purpose))
    for definition in value_list():
        key = definition.key
        if key in FUNDS and row["variant"] != "eote":
            continue
        if key in weapons.FIELDS or key in gear.FIELDS or (keys is not None and key not in keys):
            continue
        if key in ("members", "share"):
            if row["variant"] != "minion":
                continue
            row["share"] = minions.share(row)
        ops = {}
        if purpose == "edit":
            creating = not row["finished"] and row["variant"] == "eote"
            ops = {"set": bounds(key, creating=creating)} if key not in TEXT else {"set": c.Bounds(), "clear": c.Bounds()}
        if key in SKILL:
            hint = ""
            if guided and key == "rank":
                ops = {"set": c.Bounds(0, 2)}
                hint = render("hint_number", low=0, high=2)
            for skill in trained.values():
                values.append(c.Value(key, skill[key], skill[key], row["revision"], row=skill["skill_id"],
                                      ops=ops, placeholder=hint))
        else:
            value = numbers.get(key[6:]) if key.startswith("score:") else row[key]
            values.append(c.Value(key, value, value, row["revision"], ops=ops))
    notice = ""
    if guided and keys:
        if "rank" in keys:
            notice = render("build_rank_edit")
        elif "gear_name" in keys or "weapon_name" in keys:
            notice = render("build_cost_edit")
    return c.Values(row["revision"], tuple(values), edit_notice=notice)


def missing(row, numbers):
    required = ["wound_threshold"]
    if row.get("variant", "eote") == "eote":
        required[:0] = ["species", "career"]
    if row.get("variant") not in ("rival", "minion"):
        required.append("strain_threshold")
    return [label(k) for k in required if not row[k]] + [
        name for k, name in content().characteristics.items() if k not in numbers]


def required(row, numbers):
    # Wounds and attacks need thresholds and characteristics even on another player's turn.
    return missing(dict(row, species=True, career=True), numbers)


def creation_state(tx, character):
    row = sheet(tx, character)
    variant = row["variant"]
    tracks = variant if variant in ("rival", "minion") else "tracks"
    choices = tuple(tracks if k == "tracks" else k for k in forms()) + ("weapon",)
    if variant == "eote":
        choices += ("gear",)
    else:
        choices = tuple(k for k in choices if k != "funds")
    if row["finished"]:
        return c.Creation(("entry",), None, forms=choices)
    absent = missing(row, scores(tx, character))
    if required(row, scores(tx, character)):
        return c.Creation((), "entry", forms=choices, notes=(render("sheet_missing", fields=", ".join(absent)),))
    review = render("sheet_confirm", name=escape_typed(row["name"]))
    if variant == "eote":
        review += "\n" + render("advance_recheck")
    if absent:
        review += "\n" + render("sheet_blank", fields=", ".join(absent))
    need = Need(("review",), review, {"revision": row["revision"]})
    return c.Creation(("entry",), "review", forms=choices, notes=(render("sheet_review"),), need=need)


def warnings(row, tracks=("wound", "strain"), *, injury_rolled=False):
    # Core pp. 215–216. The conflicting recovery wording concerns wounds.
    if row.get("variant") == "minion":
        yield minions.count(row)
        if not minions.standing(row):
            yield render("group_out")
        return
    for key in tracks:
        if row.get("variant") == "rival":
            if key == "strain":
                continue
            if row["wound_threshold"] and row["wounds"] > row["wound_threshold"]:
                yield render("fight_defeated")
                continue
        threshold = row[key + "_threshold"]
        current = row["wounds" if key == "wound" else "strain"]
        if threshold is not None and current >= threshold:
            if injury_rolled and key == "wound" and current > threshold:
                yield render("sheet_wound_rolled")
            else:
                yield render("sheet_" + key + ("_over" if current > threshold else "_equal"))


def skill_line(skill):
    return render("sheet_skill", name=content().skills[skill["code"]]["label"], rank=skill["rank"],
                  flag=render("sheet_career" if skill["career_skill"] else "sheet_other"))


def visible(tx, character, viewer, place, row):
    for item in read_values(tx, character, None, viewer, place, "show").items:
        if row["variant"] in ("rival", "minion") and item.key.startswith("strain"):
            continue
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
    row = sheet(tx, character)
    if row["variant"] != "eote":
        return {}
    items = visible(tx, character, viewer, "private", row)
    return {v.key: v.now for v in items if v.key in TRACKS
            and (v.key != "strain" or visible_strain(tx, character, viewer))}


def sheet_title(row):
    state = render("sheet_ready" if row["finished"] else "sheet_draft")
    title = f'#{row["character_id"]} · {escape_typed(row["name"])} · {state}'
    if row["variant"] != "eote":
        title += " · " + render("fight_" + row["variant"])
    return title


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
    group = row["variant"] == "minion"
    if group:
        lines.append(render("group_rank", rank=max(0, minions.standing(row) - 1)))
    skills_title = render("sheet_skills")
    from eotebot import advancement
    player = row["variant"] == "eote"
    extra = ()
    if player:
        if not data.gear:
            lines.append(render("gear_recorded"))
        extra = (*advancement.sections(tx, row), *gear.sections(tx, row, lines))
    section = c.Section("skills", skills_title, tuple(
        c.Row(skill["skill_id"], data.skills[key]["label"], data.skills[key]["label"] if group else skill_line(skill),
              actions=(("train", render("advance_train")),) if player else ())
        for key, skill in trained.items()), form=None if group else "skill", heading=skills_title, pick="skills",
        pick_label=render("sheet_choose"), intro=render("group_skill" if group else "sheet_how"), empty=render("sheet_empty"),
        remove=render("sheet_remove"), full=render("sheet_full") if len(trained) == len(data.skills) else "")
    lines.append(render("sheet_count", n=len(trained)))
    from eotebot import rest
    parts = (section, *weapons.sections(tx, character, group=group), *rest.sections(tx, row), *extra,
             *signed.log(tx, character, "cast_signature", "log", "cast_log"))
    if player and not row["finished"]:
        from eotebot import creation_later
        if (foundation.draft(tx, character) or {}).get("applied"):
            parts = tuple(creation_later.sections(parts))
    return c.Page(sheet_title(row), tuple(fields), tuple(lines), "", ("",), parts)


def describe(row):
    return f'{row["type"]} · {content().characteristics[row["characteristic"]]}'


def pick_list(tx, key, character, viewer):
    guided = (foundation.draft(tx, character) or {}).get("applied")
    if key == "gear":
        return gear.picks(guided)
    taken = skills(tx, character)
    return c.Picks(tuple(c.Entry(code, row["label"], describe(row), words=code,
                                 disabled=render("sheet_known") if code in taken else "")
                         for code, row in content().skills.items()),
                   title=render("sheet_skills"), note=render("build_take" if guided else "sheet_how"))


def pick_card(tx, key, entry, character, viewer):
    guided = (foundation.draft(tx, character) or {}).get("applied")
    if key == "gear":
        return gear.card(entry, guided)
    if key == "skills" and entry in content().skills:
        return describe(content().skills[entry]), render("build_take" if guided else "sheet_how")
