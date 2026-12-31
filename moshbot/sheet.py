"""A typed sheet. The engine owns the editor, sections, picker and restart addresses."""
from engine.table import contracts as c
from engine.table.outcomes import refuse
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_lines, escape_typed

from moshbot import accounts, campaigns, contractors, creation, crew, death, enemies, gear, horrors, ships
from moshbot.content import content


SCORE_LIMIT = 99_999_999  # Eight digits plus a sign in the nine-character editor.
SCORE_ENTRY = c.Bounds(-SCORE_LIMIT, SCORE_LIMIT, (0, 99, "PSG p. 18"))
COUNTERS = ("health", "max_health", "wounds", "max_wounds", "stress", "minimum")
COLUMNS = ("finished", "career", *COUNTERS, "notes")


def sheet_storage():
    return (
        c.Storage("characters", "owner", ("name", "variant", "revision"), True, True),
        c.Storage("mosh_enemy_ships", "character_id", tuple("campaign_id model class thrusters battle systems hull max_hull mdmg output armed needs_weapon fuel max_fuel notes status reason".split()), False, False),
        c.Storage("mosh_engagements", "ship_id", tuple("open_event campaign_id enemy_id band range_event end_event".split()), False, False),
        c.Storage("mosh_ship_movements", "open_event", tuple("seal_event enemy_course enemy_burn course burn reveal_event controls_event advantage inclusive crew_test enemy_test outcome_event status".split()), False, False),
        c.Storage("mosh_ship_hits", "character_id", tuple("test_id open_event kind amount automatic applied_event reading status".split()), False, False),
        c.Storage("mosh_ships", "character_id", tuple("campaign_id model make source jump class thrusters battle battle_base systems hull max_hull mdmg output needs_weapon fuel max_fuel cores crew_capacity cryopods escape_pods hardpoints upgrade_slots others transponder captain cargo notes status retired_reason".split()), False, False),
        c.Storage("mosh_ship_items", "character_id", ("kind", "name", "bonus"), False, True),
        c.Storage("mosh_ship_terms", "character_id", ("employer", "bankruptcy", "debt", "resupply"), False, False),
        c.Storage("mosh_ship_fittings", "item_id", ("name", "changes", "price", "event_id", "reading"), False, False),
        c.Storage("mosh_ship_repairs", "character_id", tuple("entry kind source face name effect effects status event_id worsened_by closed_by cost repeat_of".split()), False, False),
        c.Storage("mosh_ship_crew", "character_id", ("ship_id", "event_id"), False, False),
        c.Storage("mosh_contractors", "character_id", tuple("campaign_id hirer occupation face salary combat instinct loyalty wounds max_wounds armour ap dr controller beneficiary notes owed status".split()), False, False),
        c.Storage("mosh_contractor_attacks", "character_id", tuple("name damage special".split()), False, True),
        c.Storage("mosh_contract_terms", "character_id", ("supplied", "armour_note"), False, False),
        c.Storage("mosh_contract_weapons", "character_id", ("attack_id", "profile"), False, False),
        c.Storage("mosh_loyalty", "character_id", ("test_id", "used", "cleared", "publication"), False, False),
        c.Storage("mosh_motivations", "character_id", tuple("face note shown".split()), False, False),
        c.Storage("mosh_wages", "character_id", tuple("event_id kind stage months amount due reading closed_by".split()), False, False),
        c.Storage("mosh_horrors", "character_id", ("campaign_id", "combat", "instinct", "ap", "wounds",
                                                   "max_wounds", "health", "max_health", "notes"), False, False),
        c.Storage("mosh_attacks", "character_id", ("name", "damage", "special"), False, True),
        c.Storage("mosh_deaths", "character_id", ("event_id", "campaign_id", "channel", "test_id", "seal_event",
                                                   "duration_event", "loss_event"), False, False),
        c.Storage("mosh_drafts", "character_id", ("revision", "version", "answers", "manual"), False, False),
        c.Storage("mosh_origins", "character_id", ("method", "class_changed"), True, False),
        c.Storage("mosh_accounts", "character_id", accounts.COLUMNS, True, False),
        c.Storage("mosh_debt_relief", "character_id", ("absorbed",), True, False),
        c.Storage("mosh_projects", "character_id", ("track", "event_id", "test_id", "stage", "terms"), False, False),
        c.Storage("mosh_survivors", "character_id", ("event_id", "claimed"), False, False),
        c.Storage("mosh_sheets", "character_id", COLUMNS, True, False),
        c.Storage("mosh_scores", "character_id", ("code", "score"), True, False),
        c.Storage("mosh_skills", "character_id", ("code",), True, True),
        c.Storage("mosh_conditions", "character_id", ("code", "note"), True, True),
        c.Storage("mosh_weapons", "character_id", ("profile", "shots", "manual"), True, True),
        c.Storage("mosh_defence", "character_id", gear.DEFENCE, True, False),
    )


def sheet(tx, character):
    return dict(tx.execute("SELECT name, revision, s.*, method, class_changed FROM characters "
                           "JOIN mosh_sheets s USING(character_id) LEFT JOIN mosh_origins USING(character_id) "
                           "WHERE character_id=?", (character,)).fetchone())


def scores(tx, character):
    return dict(tx.execute("SELECT code, score FROM mosh_scores WHERE character_id=?", (character,)))


def learned(tx, character):
    return dict(tx.execute("SELECT skill_id, code FROM mosh_skills WHERE character_id=? ORDER BY skill_id",
                           (character,)))


def conditions(tx, character):
    return tx.execute("SELECT condition_id, note FROM mosh_conditions WHERE character_id=? ORDER BY condition_id",
                      (character,)).fetchall()


def active(tx, character):
    """Machine effects are independent of translated reminder text."""
    for code, note in tx.execute("SELECT code,note FROM mosh_conditions WHERE character_id=? ORDER BY condition_id",
                                 (character,)):
        if code and code.isdecimal() and 1 <= int(code) <= len(content().panic):
            # Slice-one drafts stored only the face.
            code = content().panic[int(code) - 1].get("code")
        if code and code.startswith("echo:"):
            yield code, note
            continue
        if code not in ("private", "timer", "reverse", "panic_minus", "rest_minus", "mute"):
            if not code or not code.startswith("mute:") or code[5:] not in content().skills:
                code = None  # Unknown or obsolete effect. Keep its text as a manual reminder.
        yield code, note


def roll_skill(tx, character, selected, *, invalid=None):
    """PSG 19, 21 and SBT 7. A learned skill may have lost its bonus."""
    effects = list(active(tx, character))
    codes = {code for code, _ in effects}
    if "mute" in codes and not any(k and k.startswith("mute:") for k in codes):
        return refuse("sheet_bind")
    if isinstance(selected, str):
        known = set(learned(tx, character).values())
        for key, skill in content().skills.items():
            if key in known and selected.casefold() in (key, skill["name"].casefold()):
                return skill, "mute:" + key in codes, effects
    return invalid if invalid is not None else refuse("roll_skill")


def repair(row, numbers):
    if row["finished"]:
        absent = [name for key, name in content().scores.items() if key not in numbers]
        if absent:
            return render("sheet_repair", fields=", ".join(absent), page=render("form_scores"))


def score_box():
    return c.Combined("scores", {k: tuple("score:" + code for code in group)
                                 for k, group in (("stats", content().stats), ("saves", content().saves))})


def forms():
    return {"details": ("name", "career", "notes"), "scores": score_box().keys,
            "vitals": COUNTERS[:4], "stress": COUNTERS[4:]}


def value_list():
    return tuple(c.Definition(k, "stat" if k.startswith("score:") else "counter" if k in COUNTERS else "text")
                 for keys in forms().values() for k in keys) + (
        c.Definition("reminder", "text"), *(c.Definition(k, "text") for k in gear.LIMITS))


def sheet_forms():
    def field(k):
        hint = "hint_notes" if k == "notes" else "hint_class" if k == "career" else "hint_entry"
        return c.FormField(k, render(hint), required=k not in ("notes", "career"), paragraph=k == "notes",
                           maximum={"notes": 400, "name": 70, "career": 40}.get(k, 9))
    manual = c.Form("reminder", "section", (c.FormField("reminder", render("hint_reminder"),
                                                       required=True, maximum=140),))
    return tuple(score_box().form() if key == "scores"
                 else c.Form(key, "always", tuple(map(field, keys)))
                 for key, keys in forms().items()) + (manual, *gear.forms())


def name_of(tx, kind, key, owner, viewer, place):
    if kind == "form":
        return render("form_" + key)
    if kind == "value":
        if key.startswith("score:"):
            return content().scores[key[6:]]
        return render("field_" + key)


def edit_ops(key):
    # A negative maximum gets the game's specific bounds refusal, even beyond the input cap.
    low = None if key == "max_wounds" else -SCORE_LIMIT
    bounds = c.Bounds(low, SCORE_LIMIT) if key in COUNTERS else c.Bounds()
    if key.startswith("score:"):
        return {"set": SCORE_ENTRY}  # absolute scores require a number, including zero
    return {"set": bounds, "clear": bounds}


def needs_warden(score):
    return not SCORE_ENTRY.usual[0] <= score <= SCORE_ENTRY.usual[1]


def invalid_score(code, value, box=None):
    name = content().scores[code]
    field = f"{box} · {name}" if box and box != name else name
    return Msg("sheet_score_range", field=escape_typed(field), value=escape_lines(str(value)),
               low=SCORE_ENTRY.low, high=SCORE_ENTRY.high)


def _card(tx, character):
    return enemies.card(tx, character) or ships.card(tx, character) or contractors.card(tx, character) or horrors.card(tx, character)


def made_campaign(tx, character):
    if card := _card(tx, character):
        return card["campaign_id"]


def read_values(tx, character, keys, viewer, place, purpose):
    if card := _card(tx, character):
        return c.Values(card["revision"], ())
    row = sheet(tx, character)
    numbers = scores(tx, character)
    values = []
    for definition in value_list():
        key = definition.key
        if keys is not None and key not in keys:
            continue
        if key in gear.LIMITS:
            if purpose == "edit":
                values.extend(gear.edit_values(tx, character, key, row["revision"]))
            continue
        if key == "reminder":
            if purpose == "edit":
                values.append(c.Value(key, None, None, row["revision"]))
            continue
        value = numbers.get(key[6:]) if key.startswith("score:") else row[key]
        ops = edit_ops(key) if purpose == "edit" else {}
        values.append(c.Value(key, value, value, row["revision"], ops=ops))
    return c.Values(row["revision"], tuple(values))


def missing(row, numbers):
    return [render("field_" + k) for k in ("career", *COUNTERS) if row[k] is None] + [
        name for k, name in content().scores.items() if k not in numbers]


def required(row, numbers):
    # Damage and recovery use all four vital counters. Scores also feed wound and care writers.
    return missing(dict(row, career=""), numbers)


def creation_state(tx, character):
    if _card(tx, character):
        return c.Creation((), None, forms=())
    if order := creation.creation_steps(tx, character):
        return c.Creation(tuple(s.key for s in order if not s.missing),
                          next((s.key for s in order if s.missing), "review"), forms=())
    row = sheet(tx, character)
    if row["finished"]:
        return c.Creation(("entry",), None)
    absent = missing(row, scores(tx, character))
    notes = (render("sheet_missing", fields=", ".join(absent)),) if absent else (render("sheet_review"),)
    need = None
    if absent and not required(row, scores(tx, character)):
        notes = (render("sheet_blank", fields=", ".join(absent)),)
        need = c.Need(("blanks",), notes[0], {"revision": row["revision"]})
    return c.Creation((), "entry", notes=notes, need=need)


def skill_line(skill):
    return f'{skill["name"]} · {skill["tier"]} +{skill["bonus"]}'


def skill_hint(code=None, known=None):
    if code and (flags := creation.skill_flags([code], known)):
        return flags[0].text
    return "" if code else render("build_free" if content().creation else "sheet_prereq")


def visible(tx, character, viewer, place):
    """One projection for the page and the official form."""
    owner = getattr(viewer, "campaign", None) is None and place != "channel"
    shown = [item for item in read_values(tx, character, None, viewer, place, "show").items
             if owner or item.key != "notes"]
    reminders = [(n, note, code) for (n, note), (code, _) in zip(conditions(tx, character), active(tx, character))
                 if owner or code != "private"]
    return owner, shown, reminders


def report_resources(tx, character, viewer):
    _, items, _ = visible(tx, character, viewer, "private")
    return {item.key: item.now for item in items if item.key in COUNTERS}


def sheet_view(tx, character, page, viewer, place):
    reading = getattr(viewer, "access", None) == c.VIEW
    if card := enemies.card(tx, character):
        return enemies.page(tx, card, viewer.user, place)
    if card := ships.card(tx, character):
        return ships.page(tx, card, viewer.user, place)
    if card := contractors.card(tx, character):
        return contractors.page(tx, card, viewer.user, place, reading=reading)
    if card := horrors.card(tx, character):
        return horrors.page(tx, card, viewer.user, place, reading=reading)
    row = sheet(tx, character)
    owner, shown, reminders = visible(tx, character, viewer, place)
    fields = [(name_of(tx, "value", item.key, character, viewer, place),
               escape_lines(str(item.now)) if item.now not in ("", None) else "—")
              for item in shown if item.key != "name"]
    effects = {code for code, _ in active(tx, character)}
    actions = (("suspend", render("sheet_suspend")),) if "mute" in effects else ()
    taken = learned(tx, character)
    known = set(taken.values())
    skills = tuple(c.Row(n, content().skills[k]["name"],
                         " · ".join(filter(None, (skill_line(content().skills[k]), skill_hint(k, known)))), actions=actions)
                   for n, k in taken.items())
    # The standard list shows stable IDs for /warden condition. Owner cards use display order.
    notes = tuple(c.Row(n, note[:70], (f"#{n} " if code != "private" else "") + escape_typed(note)) if owner else c.Row(n, escape_typed(note))
                  for n, note, code in reminders)
    sections = (
        c.Section("skills", render("sheet_skills"), skills, pick="skills", pick_label=render("sheet_learn"),
                  heading=render("sheet_skills"), remove=render("sheet_remove"), empty=render("sheet_empty"),
                  intro=skill_hint()),
        c.Section("conditions", render("sheet_conditions"), notes, heading=render("sheet_conditions") if owner else "",
                  remove=render("sheet_remove"), empty=render("sheet_empty"), intro=render("sheet_remind"),
                  buttons=(("form:reminder", render("sheet_add")),)),
    )
    status = render("sheet_ready" if row["finished"] else "sheet_draft")
    repair_note = repair(row, scores(tx, character))
    if repair_note:
        status = render("sheet_incomplete")
    title = f'#{character} · {escape_typed(row["name"])} · {status}'
    origin = render("sheet_guided" if row["method"] == "guided" else "sheet_typed")
    if row["class_changed"]:
        origin += " " + render("sheet_reconcile")
    lines = [render("sheet_counts", skills=len(skills), conditions=len(notes)), origin,
             render("gear_help" if content().combat else "sheet_manual")]
    if content().combat:
        sections += gear.sections(tx, character, row, lines)
    if repair_note:
        lines.append(repair_note)
    if "mute" in effects:
        lines.append(render("sheet_bind"))
    if response := creation.response(row["career"]):
        lines.append(response)
    if not row["career"]:
        lines.append(render("sheet_classes", choices=", ".join(content().classes)))
    if row["health"] == 0 or row["max_wounds"] is not None and (row["wounds"] or 0) >= row["max_wounds"]:
        lines.append(render("sheet_danger"))
    if row["finished"]:
        from moshbot import downtime
        # Only a sheet screen's viewer (contracts.Viewing) knows its channel; the picker's plain Viewer reads this
        # page without one. An unknown channel counts as outside play: the notice stays and nothing is offered.
        channel = getattr(viewer, "channel", None)
        if content().death and place == "private" and death.outside_play(tx, death.character(tx, character), channel):
            lines.append(render("death_place", sheet=character))
        if owner and place == "private" and death.carried(tx, character):
            lines.append(render("death_reopen", sheet=character) if content().death else render("death_missing"))
        if (ship := ships.berth(tx, character)) and campaigns.player(tx, ship["campaign_id"], character):
            lines.append(render("ship_aboard", ship=ship["character_id"], name=escape_typed(ship["name"]))
                         if content().ships else render("ship_off"))
        fields.extend(downtime.fields(tx, character))
        if hires := [k for k in contractors.hired(tx, character)
                     if contractors.visible(tx, k, viewer.user)]:
            sections += (contractors.section("hires", render("contract_title"), map(contractors.summary, hires)),)
        if owner:
            sections += (accounts.ledger(tx, character),)
    if owner:
        if history := tuple(creation.history(tx, character)):
            archive = render("build_history")
            sections += (c.Section("creation", archive, tuple(c.Row(i, line[:70], line)
                                                           for i, line in enumerate(history, 1)), heading=archive),)
        from moshbot import warden  # the writer uses this sheet
        if logs := tuple(warden.log(tx, character, str(viewer.user))):
            sections += logs
            lines.append(logs[0].rows[0].line)
    if content().classes.get(row["career"], {}).get("session_edge"):
        games = campaigns.Roster(tx).participations(character)
        ready = games and crew.available(tx, games[0].id, character)
        lines.append(render("crew_ready" if ready else "crew_spent"))
    return c.Page(title, tuple(fields), tuple(lines), "", ("",), sections)


def pick_list(tx, key, character, viewer):
    if content().combat and key in ("weapons", "armour"):
        return gear.picks(key)
    known = set(learned(tx, character).values())
    return c.Picks(tuple(c.Entry(code, skill["name"], f'{skill["tier"]} +{skill["bonus"]}',
                                 disabled=render("sheet_known") if code in known else "")
                         for code, skill in content().skills.items()),
                   title=render("sheet_skills"), note=skill_hint())


def pick_card(tx, key, entry, character, viewer):
    if content().combat and key in ("weapons", "armour"):
        if item := gear.entry(key, entry):
            return (gear.describe(item), render("gear_replace" if key == "armour" else "gear_supply"))
    if key == "skills" and entry in content().skills:
        return (skill_line(content().skills[entry]), skill_hint(entry, set(learned(tx, character).values())) or skill_hint())
