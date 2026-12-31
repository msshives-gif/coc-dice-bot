"""Read the viewer's sheet projection. Import only into a newly allocated typed draft."""
from dataclasses import replace

from engine.forms import Omission
from engine.table.journal import Line
from engine.table.outcomes import sheet_done
from engine.text.i18n import Msg, render

from moshbot import accounts, changes, combat_content, creation, gear, sheet
from moshbot.content import content
from moshbot.form_map import CLASS_MARKS
from moshbot.pdf_values import export, number, packed, parse, report, unpack


def values(tx, n, viewer):
    owner, shown, reminders = sheet.visible(tx, n, viewer, "private")
    record = {item.key: item.now for item in shown}
    record.update({"skill:" + code: True for code in sheet.learned(tx, n).values()})
    if reminders:
        record["conditions"] = "\n".join(note for _, note, _ in reminders)
    if content().combat:
        suit = gear.defence(tx, n)
        record.update({k: suit[k] for k in ("armour", "ap", "dr")})
        if items := gear.weapons(tx, n):
            record["weapons"] = packed(list(items.values()))
        for k in ("special", "bleeding"):
            if suit[k]:
                record[k] = suit[k]
    if owner:
        from moshbot import downtime
        studies = [terms for stage, terms in downtime.projects(tx, n) if stage == "study"]
        if studies:
            record["study"] = ", ".join(item["name"] for item in studies)
            record["duration"] = render("pdf_duration", years=", ".join(str(item["years"]) for item in studies))
    if owner or sheet.sheet(tx, n)["finished"]:
        money = accounts.account(tx, n)
        record["contribution"] = accounts.contribution(tx, n)
        record.update({k: money[k] for k in ("credits", "debtors", "survived")})
    fields, notes = export("character", record)
    if owner and money["response"] and money["response"] != record["career"]:
        notes.append(Omission(render("dock_response"), money["response"], "pdf_discord"))
    if reminders:
        notes.append(Omission(render("sheet_conditions"), "", "pdf_reminders"))
    return record["name"], fields, notes


def _armour(data):
    keys = [k for k in ("armour", "ap", "dr") if k in data.values]
    if not keys:
        return {}
    try:
        if "armour" not in keys and all(number(data.values[k], 0, 0) == 0 for k in keys):
            return {}  # An empty suit has no stored row.
        if not content().combat or "armour" not in keys or "ap" not in keys:
            raise ValueError
        suit = gear.typed(dict(move="armour", gear_name=data.values["armour"],
                               ap=number(data.values["ap"], 0, 9999),
                               dr=number(data.values.get("dr", "0"), 0, 9999)))
        return dict(armour=suit["name"], ap=suit["ap"], dr=suit["dr"])
    except ValueError:
        for key in keys:
            data.skip(key, "pdf_suit")
        return {}


def _weapons(data):
    if "weapons" not in data.values:
        return []
    try:
        if not content().combat:
            raise ValueError
        items = unpack(data.values["weapons"])
        for item in items:
            if not isinstance(item, dict):
                raise ValueError
            loaded = item.pop("loaded", item.get("shots"))
            hand = item.pop("hand", item.get("manual", False))
            combat_content.weapon(item, "weapons", content().combat)
            if (type(hand) is not bool or (item["shots"] is None and (hand or loaded is not None))
                    or item["shots"] is not None and
                    (type(loaded) is not int or not 0 <= loaded <= item["shots"])):
                raise ValueError
            item.update(loaded=loaded, hand=hand)
        return items
    except (ValueError, TypeError, RecursionError):
        data.skip("weapons")
        return []


def _debt(data, minimum):
    # A later increase to the minimum cannot tell us how much earlier relief remains.
    keys = [k for k in ("debtors", "contribution") if k in data.values]
    try:
        count = number(data.values.get("debtors", "0"), 0, 2**63 - 1)
        if count and "contribution" not in keys:
            raise ValueError
        points = number(data.values.get("contribution", "0"), 0, min(minimum, count))
        return count, points
    except ValueError:
        for key in keys:
            data.skip(key, "pdf_debt")
        return 0, 0


def _notes(data):
    text = data.values.get("notes", "")
    if len(text) > 400:
        data.skip("notes")
        text = ""
    for name, value in data.extras:
        proposed = "\n".join(filter(None, (text, name, value)))
        if len(proposed) <= 400:
            text = proposed
            why = "pdf_in_notes"
        else:
            why = "pdf_room"
        data.notes.append(Omission(name, value, why))
    return text


def draft(call, raw):
    tx, n = call.tx, call.character
    data = parse("character", raw)
    row, scores, skills = sheet.sheet(tx, n), {}, []
    book = content()
    money = accounts.account(tx, n)
    floor = book.rules["minimum"]
    bounds = {k: (int(k == "max_health"), sheet.SCORE_LIMIT) for k in sheet.COUNTERS}
    bounds.update(stress=(0, book.rules["cap"]), minimum=(0, book.rules["cap"]),
                  credits=(0, 2**63 - 1), survived=(0, sheet.SCORE_LIMIT))
    accepted = set()
    from engine.table.changes import counter_edit
    from engine.table.contracts import Edit
    from engine.table.exceptions_log import warning
    score_errors, warnings = [], []
    for key, value in data.values.items():
        try:
            if key.startswith("score:"):
                raw = value.strip().replace("−", "-")
                if raw.startswith("+") and raw[1:].isdecimal():
                    raw = raw[1:]
                parsed = number(raw, sheet.SCORE_ENTRY.low, sheet.SCORE_ENTRY.high)
                scores[key[6:]] = counter_edit(Edit(key, "set", parsed), sheet.SCORE_ENTRY, absolute=True,
                                              warnings=warnings, label=book.scores[key[6:]])
            elif key.startswith("skill:") and value:
                skills.append(key[6:])
            elif key == "career":
                row[key] = changes.class_name(Edit(key, "set", value), None, warnings)
            elif key in CLASS_MARKS[1:] and value != data.values.get("career"):
                data.skip(key, "pdf_class_mark")
            elif key in ("study", "duration"):
                data.skip(key, "pdf_study")
            elif key in bounds:
                dest = money if key in money else row
                dest[key] = number(value, *bounds[key])
                accepted.add(key)
        except ValueError:
            if key.startswith("score:"):
                score_errors.append(sheet.invalid_score(key[6:], value, data.boxes[key]))
            else:
                data.skip(key)
    warnings.extend(creation.skill_flags(skills, set(skills)))
    if issue := warning(call, warnings):
        return issue
    if not changes.valid_health(row):
        data.skip("health")
        row["health"] = None
    if not changes.valid_stress(row):
        if "stress" in accepted:
            data.skip("stress")
        row["stress"] = max(floor, row["minimum"])
    money["debtors"], points = _debt(data, row["minimum"])
    row["notes"] = _notes(data)
    suit, weapons = _armour(data), _weapons(data)
    lines = [Line(k, None, row[k]) for k in ("name", *sheet.COLUMNS[1:]) if row[k] not in (None, "")]
    lines.extend(Line("score:" + k, None, v) for k, v in scores.items())
    changes.save(tx, n, row, scores)
    for code in skills:
        tx.execute("INSERT INTO mosh_skills(character_id,code) VALUES(?,?)", (n, code))
        lines.append(Line("skill", None, code))
    for note in data.values.get("conditions", "").splitlines():
        if note.strip() and note.isprintable() and len(note) <= 140:
            changes.add_condition(tx, n, note, "private")
            lines.append(Line("condition", None, note))
            why = "pdf_reminders"
        else:
            why = "pdf_invalid"
        data.notes.append(Omission(data.boxes["conditions"], note, why))
    if suit:
        gear.store(tx, n, gear.defence(tx, n) | suit)
        lines.extend(Line(k, None, v) for k, v in suit.items())
    for item in weapons:
        gear.add(tx, n, item)
        lines.append(Line("weapon", None, item["name"]))
    if any(money.values()):
        accounts.store(tx, n, money)
        if money["debtors"]:
            accounts.protect(tx, n, money["debtors"], points)
            lines.append(Line("contribution", None, points))
        lines.extend(Line(k, None, v) for k, v in money.items() if v)
    call.journal.event("create", n, lines=tuple(lines))
    detail = Msg("pdf_created", sheet=n, notes="\n".join(filter(None, (*score_errors, report(data.notes)))))
    return replace(sheet_done(n), redraw=(f"edit:{n}",), detail=detail)
