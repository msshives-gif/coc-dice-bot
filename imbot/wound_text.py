"""What the table reads about wounds, Critical Wounds, conditions and Fumbles, from an event's saved lines and the
content file (the writers are imbot/wound_changes.py)."""
from __future__ import annotations

from engine.text.i18n import render
from engine.text.post_text import escape_markdown

from imbot.content import content
from imbot.sheet import CONDITION, CRITICAL, FACTS, condition_label, fact_text


def sheet_name(tx, character):
    """The sheet's name, with its number when the player has another of that name."""
    row = tx.execute("SELECT name, (SELECT count(*) FROM characters o WHERE o.owner=c.owner AND o.name=c.name) "
                     "FROM characters c WHERE character_id=?", (character,)).fetchone()
    if not row:
        return render("wound_sheet_gone", id=character)
    name = escape_markdown(row[0])
    return render("wound_sheet_twin", name=name, id=character) if row[1] > 1 else name


def _about(line, entry, location):
    return dict(id=line["row"], location=escape_markdown(location),
                name=escape_markdown(content().critical_wounds[entry]["name"]))


def _critical_lines(tx, line, lines, typed):
    entry = content().critical_wounds[line["new"]]
    location = next((item["new"] for item in lines if item["key"] == "location" and item["row"] == line["row"]), "")
    out = [render("critical_post" if line["row"] is not None else "critical_post_pending", id=line["row"],
                  location=escape_markdown(location), name=escape_markdown(entry["name"]), severity=line["asked"])]
    out.append(escape_markdown(entry["effects"]))
    if entry["needs_treatment"]:
        out.append(render("critical_treatment", treatment=escape_markdown(entry["treatment"]),
                          note=content().wound_notes["treatment"]))
    elif not entry["deadly"]:
        out.append(render("critical_no_treatment"))
    if entry["further"]:
        out.append(escape_markdown(entry["further"]))
    if typed and entry["conditions"]:
        listed = ", ".join(condition_label(g["name"], g["grade"]) for g in entry["conditions"])
        out.append(render("critical_conditions_listed", conditions=escape_markdown(listed)))
    if entry["deadly"]:
        out.append(render("critical_deadly", note=content().wound_notes["deadly"]))
    return out


def condition_line(line):
    name, old, new = line["asked"], line["old"], line["new"]
    if new is None:
        return render("condition_removed", name=escape_markdown(condition_label(name, old)))
    label = escape_markdown(condition_label(name, new))
    if old == new:
        top = new == len(content().conditions[name]["steps"])
        return render("condition_top" if top else "condition_same", name=label)  # W25: no further step
    if old is not None and new < old:
        return render("condition_lowered", name=label)
    return render("condition_gained", name=label)


def tell_event(tx, kind, owner, changes, viewer, place, *, name=None, campaign=None):
    """Lines for one wound, condition or Fumble event, from its saved lines and the content file. ``name``: the
    record's name as it was saved (an attack's), instead of its name now.

    Startup checks the rows still on sheets. An old event may name an entry a newer file dropped.
    """
    try:
        return _tell_event(tx, kind, owner, changes, name, campaign, place == "channel")
    except KeyError:
        return [render("wound_event_unlisted", kind=kind)]


def _tell_event(tx, kind, owner, changes, saved=None, campaign=None, public=False):
    if public and kind == "condition" and changes and changes[-1]["key"] == "resolution":
        return [render("state_line", name=saved or sheet_name(tx, owner), effect=render("care_"+changes[-1]["new"]))]
    if kind == "fumble":
        face = changes[0]["new"]
        row = content().fumble_for(face)
        out = [render("fumble_post", roll=face, name=escape_markdown(row["name"])), escape_markdown(row["effect"])]
        # Whose Fumble it is: the sheet named, or nobody's.
        if owner:
            out[0] = render("wound_whose", name=saved or sheet_name(tx, owner), line=out[0])
        else:
            out[0] = render("fumble_no_sheet", line=out[0])
        # The table takes no sheet, so nothing it gives is recorded.
        named = [name for name in content().conditions if name in row["effect"]]
        if named and campaign:
            return out + [render("cast_fumble", which=escape_markdown(", ".join(named)), sheet=owner, campaign=campaign)]
        return out + ([render("fumble_conditions", which=escape_markdown(", ".join(named)))] if named else [])
    out = []
    name = sheet_name(tx, owner) if saved is None else saved
    typed = any(item["key"] == "typed" for item in changes)
    about = next((_about(item, item["new"], item["asked"]) for item in changes if item["key"] == "about"), None)
    remains = [item for item in changes if item["key"] == "remains"]
    highest = next((item["new"] for item in changes if item["key"] == "maximum"), None)
    for line in changes:
        key = line["key"]
        if key == "wounds":
            healed = line["old"] - line["new"]
            word = "wound_taken" if kind != "heal" else "wound_healed" if healed == line["asked"] else "wound_healed_part"
            out.append(render(word, name=name, amount=line["asked"], healed=healed, old=line["old"], new=line["new"]))
            if highest is not None:  # the table sees how close the maximum is
                out[-1] += render("wound_of_maximum", maximum=highest)
        elif key == "resolution":
            out.append(render("care_" + line["new"]))
        elif key == "stopped":
            out.append(render("state_stopped"))
        elif key == "maximum_check":
            out.append(render("care_prompt"))
        elif key == "recovery":
            out.append(render("care_" + line["new"]))
        elif key == "settled":
            out.append(render("wounds_settled", name=name, wounds=line["old"], maximum=line["new"]))
        elif key == "excess":
            out.append(render("wound_excess", excess=line["new"]))
        elif key == "location_roll":
            out.append(render("wound_location_roll", roll=line["new"]))
        elif key == "severity_roll":
            out.append(render("wound_severity_roll", roll=line["new"], excess=line["asked"]))
        elif key == "critical" and line["new"] is not None:
            out += _critical_lines(tx, line, changes, typed)
        elif key == "critical":
            out.append(render("critical_removed", **about))
        elif key == "treated":
            out.append(render("critical_marked_treated" if line["new"] else "critical_marked_untreated", **about))
        elif key in ("further", "further_if", "further_here"):
            note = escape_markdown(content().critical_wounds[line["new"]]["further"])
            out.append(render("wound_"+key, note=note, **_about(line, line["new"], line["asked"])))
        elif key == "cause":
            out.append(render("wound_cause", name=escape_markdown(line["new"]),
                              note=escape_markdown(content().conditions[line["new"]]["at_maximum"])))
        elif key == "added_source":
            out.append(render("cast_source", name=escape_markdown(line["asked"]), source=escape_markdown(line["new"])))
        elif key == "added_duration":
            out.append(render("cast_duration", name=escape_markdown(line["asked"]), until=escape_markdown(line["new"])))
        elif key == "durations" and campaign and (public or kind == "condition"):
            # A direct condition change includes all durations in the owner's ending line.
            continue
        elif key == "durations":
            out.append(render("condition_durations", name=escape_markdown(line["asked"]),
                              until=escape_markdown(line["new"])))
        elif key == "ending" and campaign and public and any(
                c["key"] == "condition" and c["old"] is not None for c in changes):
            out.append(render("condition_ending", removal=escape_markdown(content().conditions[line["asked"]]["removal"])))
        elif key == "ending":
            out.append(render("condition_lasts", until=escape_markdown(line["new"]),
                              removal=escape_markdown(content().conditions[line["asked"]]["removal"])))
        elif key == "condition" and campaign and line["old"] == line["new"]:
            out.append(render("cast_step", name=escape_markdown(condition_label(line["asked"], line["new"]))))
        elif key == "condition":
            out.append(condition_line(line))
        elif key in (*CRITICAL, *CONDITION):
            value = line["new"]
            if key == "cw_treated":
                value = render("answer_yes" if value else "answer_no")
            out.append(render("sheet_changed", field=render("field_"+key), row=f" #{line['row']}",
                              value=escape_markdown(str(value)) or "—"))
        elif key == "remains" and line is remains[0]:
            sources = not campaign or not public
            labels = ", ".join(condition_label(item["asked"], item["new"])
                               + (f" [{item['old']}]" if sources and item["old"] else "") for item in remains)
            out.append(render("cast_remains" if campaign else "critical_remains",
                              conditions=escape_markdown(labels), sheet=owner, campaign=campaign))
        elif key == "also_from":
            out.append(render("critical_also_from", name=escape_markdown(line["asked"]),
                              wounds=", ".join(f"#{n}" for n in line["new"].split(", "))))
        elif key == "over_maximum" and campaign:
            out.append(render("cast_over", wounds=line["new"], maximum=line["asked"]))
        elif key in FACTS:
            out.append(fact_text(key, line["new"], line["asked"]))
    if kind not in ("damage", "heal") and out:
        out[0] = render("wound_whose", name=name, line=out[0])  # those two already name the character
    return out
