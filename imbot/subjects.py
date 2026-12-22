"""Search the same subjects that a locked roll can resolve."""
from dataclasses import replace

from engine.table.contracts import Suggestion
from engine.table.records import Outcome, Rules, Subject, Viewer
from engine.text.i18n import Msg
from engine.text.post_text import escape_markdown

from imbot.content import content
from imbot.rules import PROFILE, VERSION
from imbot.sheet import read_values, special_label


VALUE_LIMIT = 1000


def rules_in_force(tx, campaign, character):
    return Rules(PROFILE.copy(), VERSION)


def find_name(names, typed):
    return next((name for name in names if name.casefold() == typed.strip().casefold()), None)


def specialisation(skill, name):
    return next((s for s in skill["specialisations"] if s["name"].casefold() == name.casefold()), None)


def _subjects(tx, character, viewer, place, purpose):
    # pp. 91–92, 185–186. Include listed subjects even when there is no row.
    values = read_values(tx, character, None, viewer, place, "rule").items
    items = {v.key: v for v in values if v.row is None}
    for short, name in content().characteristics.items():
        key = "stat:"+short
        yield Subject("stat", key, name, items[key].now, dict(characteristic=short, kind="ordinary")), (short,)
    rows = [v for v in values if v.key == "rating"]
    for parent, skill in content().skills.items():
        key = "skill:"+parent
        value = items[key]
        parts = dict(value.parts, kind=skill["kind"])
        restriction = skill["requirement"] if not parts["advances"] else ""
        parent_requirement = restriction
        yield Subject("skill", key, parent, value.now, parts,
                      "ask" if restriction else "yes", restriction or None), ()
        present = set()
        selections = []
        for row in rows:
            if row.parts["skill"] == parent:
                p = row.parts
                present.add(p["name"].casefold())
                selections.append((p["name"], p["subject"], row.now, p["advances"], f"row:{row.row}"))
        for spec in skill["specialisations"]:
            name = spec["name"]
            if spec["subject"] or name.casefold() not in present:
                selections.append((name, "", value.now, 0, f"spec:{parent}:{name}"))
        for name, subject, score, count, selection in selections:
            spec = specialisation(skill, name)
            # pp. 92, 98. Training in this entry settles both prerequisites.
            own = (spec or {}).get("requirement", "")
            needs = dict.fromkeys(filter(None, (parent_requirement, own)))
            restriction = "" if count else " ".join(needs)
            label = special_label(parent, name, subject)
            detail = dict(parts, parent=parent, specialisation=name, subject=subject, steps=count)
            aliases = (name,)
            if subject:
                aliases = (f"{name} ({subject})",)
                if subject.casefold() != name.casefold():
                    aliases += (subject,)
            yield Subject("specialisation", selection, label, score, detail,
                          "ask" if restriction else "yes", restriction or None), aliases


def suggest_subjects(tx, text, viewer, place, character, rules, purpose):
    if character is None or not tx.execute("SELECT 1 FROM characters WHERE character_id=? AND owner=?",
                                            (character, viewer.user)).fetchone():
        return ()
    query = text.strip().casefold()
    matches = []
    for item, aliases in _subjects(tx, character, viewer, place, purpose):
        if any(query in name.casefold() for name in (item.label, *aliases)):
            matches.append(Suggestion(item.key, item.label, item.value))
    return tuple(matches[:25])


def _typed_label(call, text):
    # An autocomplete selection can arrive before the player supplies a value.
    prefix, _, key = text.partition(":")
    if prefix == "stat":
        return content().characteristics.get(key)
    if prefix == "skill":
        return find_name(content().skills, key)
    if prefix == "spec":
        for parent, skill in content().skills.items():
            for entry in skill["specialisations"]:
                if key == f"{parent}:{entry['name']}":
                    return special_label(parent, entry["name"], "")
        return None
    if prefix == "row":
        row = call.tx.execute("""
            SELECT skill, s.name, subject FROM im_specialisations s
            JOIN characters USING(character_id) WHERE specialisation_id=? AND owner=?
        """, (key, call.actor)).fetchone()
        return special_label(*row) if row else None
    return text


def _topic(item, text):
    if item.kind != "specialisation":
        return None
    parent, name = item.parts["parent"], item.parts["specialisation"]
    for prefix in (name+" (", f"{parent} ({name} · "):
        if text.casefold().startswith(prefix.casefold()):
            subject = text[len(prefix):-1].strip()
            if item.parts["subject"]:
                return item if subject.casefold() == item.parts["subject"].casefold() else None
            spec = specialisation(content().skills[parent], name)
            if spec and spec["subject"] and 0 < len(subject) <= 32 and subject != "-" and subject.isprintable():
                return replace(item, label=special_label(parent, name, subject),
                               parts=dict(item.parts, subject=subject))
    return None


def resolve_subject(call, text, character, number, purpose):
    text = text.strip()
    if not text:
        return Outcome("refused", Msg("roll_subject"))
    if character is None:
        if type(number) is not int or abs(number) > VALUE_LIMIT or len(text) > 80 or not text.isprintable():
            return Outcome("refused", Msg("roll_typed"))
        label = _typed_label(call, text) if ":" in text else text
        if not label:
            return Outcome("refused", Msg("roll_subject"))
        return Subject("typed", "typed", label, number, {"kind": "ordinary"})
    if number is not None:
        return Outcome("refused", Msg("roll_sheet_number"))
    query = text.casefold()
    found = []
    general = []
    for item, aliases in _subjects(call.tx, character, Viewer(call.actor, character), "private", purpose):
        if item.key.casefold() == query:
            found = [item]
            break
        if any(query == name.casefold() for name in (item.label, *aliases)):
            found.append(item)
        elif text.endswith(")") and (topic := _topic(item, text)):
            if item.parts["subject"]:
                found.append(topic)
            else:
                general.append(topic)
    found = found or general
    if not found:
        return Outcome("refused", Msg("roll_subject"))
    if len(found) > 1:
        choices = ", ".join(escape_markdown(f.label) for f in found)
        return Outcome("refused", Msg("roll_ambiguous", choices=choices))
    item, = found
    if item.value is None:
        name = content().characteristics[item.parts["characteristic"]]
        return Outcome("refused", Msg("roll_blank", name=name))
    if not call.tx.execute("SELECT finished FROM im_sheets WHERE character_id=?", (character,)).fetchone()[0]:
        return Outcome("refused", Msg("roll_draft"))
    return item
