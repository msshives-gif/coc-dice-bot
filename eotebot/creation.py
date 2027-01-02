"""Guided foundation. Navigation and the Review index belong to the shared frame."""
from dataclasses import replace

from engine.table import contracts as c
from engine.table.steps import Control, Finding, Panel, Step, Target, Verdict, paused
from engine.table.ticks import Many
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed as escape

from eotebot import foundation as f, trees
from eotebot.content import content


def word(key, **values):
    return render("build_" + key, **values)


def open_draft(tx, character, user, revision):
    return tx.execute("SELECT 1 FROM live_characters c JOIN eote_creation d USING(character_id) "
                      "JOIN eote_sheets s USING(character_id) WHERE character_id=? AND c.owner=? "
                      "AND s.finished=0 AND (? IS NULL OR c.revision=?)",
                      (character, str(user), revision, revision)).fetchone()


def build_text(key, lang, **values):
    return render("share_" + key, lang, **{k: v for k, v in values.items() if k in ("actor", "id", "channel")})


def button(key, label=None, **kwargs):
    return Control(key, label or word(key), after=Target("stay"), **kwargs)


def menu(key, rows):
    return button(key, choices=tuple(c.Entry(r["key"], r["label"], "") for r in rows))


def panel(controls, *lines):
    return Panel(tuple(controls), c.Page("", (), tuple(lines), "", ()))


def typed(label="typed"):
    return Control("typed", word(label), confirm=True)


def rank_steps(a):
    if f.species(a) and any(not keys for _, keys, _ in f.grants(a)):
        return ("basic", "bonus", "outside_pick")
    return ("ranks",)


def groups(a, step):
    for group in f.groups(a):
        key = group[0]
        if step == "ranks" or step == key or step == "outside_pick" and key.startswith("grant"):
            yield group


def missing(a, step):
    if step == "obligation":
        if "value" not in a:
            yield word("party") + " / " + word("agreed")
        if not f.labels(a):
            yield word("type")
        if f.odd(a) and "larger" not in a:
            yield word("split")
    elif step == "extras":
        if "extras" not in a:
            yield word("pick_extras")
    elif step == "species":
        if not f.species(a):
            yield word("species")
        else:
            if f.species(a).get("options") and not f.option(a):
                yield word("form")
            for key, keys, count in f.grants(a):
                if keys and len(keys) > count and len(a.get(key, ())) != count:
                    yield word("species_pick") + " · " + pick_count(count)
    elif step in ("career", "spec"):
        if not getattr(f, step)(a):
            yield word(step)
    elif step in rank_steps(a):
        for key, eligible, count in groups(a, step):
            if not set(a.get(key, ())).issubset(eligible):
                yield word("conflict")
            if len(a.get(key, ())) != count:
                yield progress(a, key, count)
        if any(rank > 2 for rank in f.ranks(a).values()):
            yield word("conflict")


def progress(a, key, count):
    label = "outside_pick" if key.startswith("grant") else key
    return word("count", group=word(label), chosen=len(a.get(key, ())), count=count)


def pick_count(count):
    return word("one_pick") if count == 1 else word("pick", count=count)


def summary(a, key):
    if key == "obligation":
        if a.get("value") and not f.labels(a):
            return word("starting", value=a["value"])
        return "\n".join(filter(None, (escape(f.debt(a)), f.obligation_limit(a))))
    if key == "extras":
        totals = f.costs(a)
        room = word("room", room=a["value"] - totals["cost"], value=a["value"],
                    total=a["value"] + totals["cost"], xp=totals["xp"], credits=totals["credits"])
        return "\n".join(filter(None, (room, f.obligation_limit(a))))
    if key in ("species", "career", "spec"):
        return (getattr(f, key)(a) or {}).get("label", "")
    if key == "apply":
        return word("not_applied")
    return "\n".join(f.names(a[k]) for k, _, _ in groups(a, key) if a.get(k))


def order(a):
    if a is None:
        return ()
    if not a:
        return (Step("paused", word("paused"), "", (word("changed"),), code=15, numbered=False),)
    available = True
    steps = []
    early = ("obligation", "extras", "species", "career", "spec")
    for key in (*early, *rank_steps(a), "apply"):
        number = early.index(key)+1 if key in early else 7 if key == "apply" else 6
        need = tuple(missing(a, key)) if available else ()
        steps.append(Step(key, word(key), summary(a, key) if available or key == "apply" else "", need, available,
                          stage=(number, 11), resume=key == "apply" and bool(a.get("undone"))))
        available = available and not need
    return tuple(steps)


def creation_steps(tx, character):
    from eotebot import creation_later as later
    a = f.draft(tx, character)
    if a and a.get("applied"):
        return later.order(tx, character, a)
    return order(a)


def step_valid(tx, character, key, detail, page):
    from eotebot import creation_later as later
    if key == "editor":
        return later.editor_valid(tx, character, detail)
    return not detail or key in ("species", "career", "spec") and detail == "swap"


def obligation_panel(a):
    table = f.obligation()
    lines = [word("concept"), word("visibility")]
    entries = []
    for row in table["party"]:
        size = str(row["players"])
        party = size + ("+" if row is table["party"][-1] else "")
        title = word("solo" if party == "1" else "party_row", party=party, value=row["value"])
        entries.append(c.Entry(size, title, ""))
    lines.extend((word("agree"), word("permission")))
    lines.extend(readings(a))
    controls = [button("party", choices=tuple(entries)), menu("type", table["types"]),
                button("roll", word("reroll")) if f.labels(a) else button("roll", kind="step")]
    for key, field, limit in (("agreed", "value", 3), ("own", "label", 40)):
        controls.append(button(key, fields=(c.FormField(field, "", maximum=limit, required=True, caption=word(field)),)))
    if f.odd(a):
        controls.extend(button(f"larger_{i}", word("larger", label=name), disabled=a.get("larger") == i)
                        for i, name in enumerate(f.labels(a)))
    return panel(controls, *lines)


def readings(a):
    seen = set()
    for face in a.get("rolls", ()):
        row = band(face)
        key = row and row["key"]
        label = row["label"] if row else word("twice")
        yield f"d100 · {face} · " + label + (" · " + word("repeat") if key in seen else "")
        seen.add(key)


def band(face):
    return next((r for r in f.obligation()["types"] if r["low"] <= face <= r["high"]), None)


def extras_panel(a):
    left = a["value"] - f.costs(a)["cost"]
    controls, lines = [], []
    for row in f.obligation()["extras"]:
        taken = row["key"] in a.get("extras", ())
        blocked = not taken and left < row["cost"]
        text = word("extra_row", label=row["label"], amount=row["amount"], cost=row["cost"], unit=word(row["bonus"]))
        label = word("remove", label=row["label"]) if taken else row["label"]
        lines.append(text + (" · " + word("full") if blocked else ""))
        controls.append(button("extra_" + row["key"], label))
    none = a.get("extras") == []
    if none:
        lines.insert(0, word("no_extras"))
    return panel([*controls, button("none", disabled=none)], *lines, word("shared"))


def species_panel(a, swapping=False):
    row = f.species(a)
    if not row or swapping:
        rows = content().creation["species"]
        choice = menu("species", rows)
        if swapping:
            choice = replace(choice, after=Target("species"))
        return panel([choice, typed("unlisted")], word("new_species"),
                     *(" · ".join((r["label"], f.scores(r), f.bases(r))) for r in rows))
    controls = []
    lines = [f.scores(row), f.bases(row), f.totals(a)]
    for form in row.get("options", ()):
        selected = a.get("option") == form["key"]
        controls.append(button("form_" + form["key"], f'{form["label"]} +{form["xp"]}', disabled=selected))
        if selected:
            lines.append(form["label"])
    for key, keys, count in f.grants(a):
        if not keys:
            lines.append(word("later", count=count))
        elif len(keys) == count:
            lines.append(word("fixed", skills=f.names(keys)))
        else:
            if not any(c.many for c in controls):
                lines.insert(0, row["label"])
            picks(a, key, keys, count, controls, lines)
    if free := f.talents(a):
        lines.append(word("talents", talents=", ".join(free)))
    return panel([*controls, Control("reset_species", word("reset_species"), detail="swap")], *lines, word("abilities", page=row["page"]))


def tree_panel(a, key, swapping=False):
    is_spec = key == "spec"
    row = f.spec(a) if is_spec else f.career(a)
    if not row or swapping:
        rows = ([r for r in content().trees["specialisations"].values() if r["career"] == a["career"]]
                if is_spec else list(content().trees["careers"].values()))
        choice = menu(key, rows)
        if swapping:
            choice = replace(choice, after=Target(key))
        lines = [word("first_spec")] if is_spec else []
        return panel([choice], *lines, *(r["label"] + " · " + f.names(r["skills"]) for r in rows))
    counts = f.allowances(a)
    lines = [f.names(row["skills"]), pick_count(counts["specialisation"]) if is_spec
             else word("career_ranks", count=counts["career"])]
    if is_spec:
        state = trees.Sheet(content(), dict(career=f.career(a)["label"], specialisations=row["label"],
                                            experience=f.funds(a)[0]), {})
        lines.extend((state.summary(a["spec"], title=row["label"]), word("spec_warning")))
    return panel([Control("reset_" + key, word("reset_" + key), detail="swap")], *lines)


def picks(a, key, keys, count, controls, lines):
    chosen = a.get(key, ())
    family = "grant" if key.startswith("grant") else key
    label = word("group_" + family).capitalize()
    if family == "grant":
        ranks = f.ranks(a)
        capped = [k for k in keys if k not in chosen and ranks[k] >= 2]
        if capped:
            lines.append(word("replace_bonus", skills=f.names(capped)))
    entries = tuple(c.Entry(k, f.skill(k)) for k in keys)
    controls.append(Control(key, label, choices=entries, many=Many(count, ticked=tuple(chosen), exact=True)))


def step_ticks(tx, character, step, selections):
    a = f.draft(tx, character)
    saved = f.ranks(a)
    a.update(selections)
    ranks = f.ranks(a)
    if step == "species":
        # A new species grant has priority over the old specialisation pick.
        for key in a.get("bonus", ()):
            if ranks[key] > 2:
                ranks[key] -= 1
    omitted = ()
    lines = []
    if step in ("basic", "bonus", "ranks", "outside_pick"):
        # An existing cap can be released by another menu. A new clash stays editable.
        omitted = tuple((group, k) for group, keys, _ in groups(a, step) for k in keys
                        if k not in selections[group] and saved[k] >= 2 and ranks[k] >= 2)
        if omitted:
            lines.append(word("limit", skills=f.names(dict.fromkeys(k for _, k in omitted))))
        if not any(missing(a, step)):
            lines.append(word("done"))
    over = [k for k in ranks if ranks[k] > 2]
    blocked = Msg("build_limit", skills=f.names(over)) if over else ""
    return Verdict(tuple(lines), blocked, omitted)


def view(a, key):
    if not a:
        findings = (Finding("paused", word("paused"), reason=word("changed")),) if key == "review" else None
        return paused(typed(), word("restart"), installed=bool(content().creation), findings=findings)
    if key == "review":
        return panel([typed(), Control("apply", word("apply"), disabled=not order(a)[-1].available,
                                       confirm=True)])
    if key == "obligation":
        return obligation_panel(a)
    if key == "extras":
        return extras_panel(a)
    if key == "species":
        return species_panel(a)
    if key in ("career", "spec"):
        return tree_panel(a, key)
    if key == "apply":
        return panel([Control("apply", word("apply"), confirm=True), typed()], *f.foundation(a))
    lines, controls = [], []
    for group, keys, count in f.grants(a):
        if keys:
            lines.append(word("fixed", skills=f.names(keys if len(keys) == count else a[group])))
    if key == "outside_pick":
        lines.append(word("excluded") + " · " + f.names(f.flags(a)))
    for group in groups(a, key):
        picks(a, *group, controls, lines)
    return panel(controls, *lines)


def step_view(tx, character, key, detail):
    from eotebot import creation_later as later
    a = f.draft(tx, character)
    if a and a.get("applied"):
        return later.view(tx, character, a, key)
    if detail == "swap" and a and key in ("species", "career", "spec") and a.get(key):
        return species_panel(a, swapping=True) if key == "species" else tree_panel(a, key, swapping=True)
    return view(a, key) if not detail else panel([])
