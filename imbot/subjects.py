"""Search the same subjects that a locked roll can resolve."""
import json
from collections import Counter
from dataclasses import replace

from engine.storage.campaigns import latest_settings
from engine.storage.channel_links import linked_channel, linked_to_campaign
from engine.table.contracts import Suggestion
from engine.table.results import PUBLIC_TEST
from engine.table.records import Outcome, Rules, Subject, Viewer
from engine.text.i18n import Msg, render
from engine.text.limits import fit
from engine.text.post_text import escape_markdown

from imbot import card_profiles, combatants, creation, gear_sheet, talents
from imbot.talent_content import valid_topic
from imbot.content import content, find_name  # noqa: F401 (read from here too)
from imbot.rules import PROFILE, VERSION
from imbot.sheet import read_values, special_label


VALUE_LIMIT = 1000


def rules_in_force(tx, campaign, character):
    if campaign is not None and (settings := latest_settings(tx, campaign)):
        profile = json.loads(settings[1])
        return Rules(profile["values"], profile["version"])
    return Rules(PROFILE.copy(), VERSION)


def specialisation(skill, name):
    return next((s for s in skill["specialisations"] if s["name"].casefold() == name.casefold()), None)


def _subjects(tx, character, viewer, place, purpose):
    # pp. 91–92, 185–186. Include listed subjects even when there is no row.
    if combatants.card(tx, character):
        yield from card_profiles.subjects(card_profiles.scores(tx, character))
        return
    values = read_values(tx, character, None, viewer, place, "rule").items
    items = {v.key: v for v in values if v.row is None}
    for short, name in content().characteristics.items():
        key = "stat:"+short
        yield Subject("stat", key, name, items[key].now, dict(characteristic=short, kind="ordinary")), (short,)
    rows = [v for v in values if v.key == "rating"]
    access = talents.grants(talents.rows(tx, character))
    legacy, = tx.execute("SELECT talents FROM im_sheets WHERE character_id=?", (character,)).fetchone()
    paths = talents.access_paths()
    gated = {} if talents.legacy_parts(legacy) else paths

    def requirement(path, words):
        if words and (names := paths.get(path)) and not any(name in words for name in names):
            return words + " " + render("talent_access", choices=", ".join(sorted(names)))
        return words

    for parent, skill in content().skills.items():
        key = "skill:"+parent
        value = items[key]
        parts = dict(value.parts, kind=skill["kind"])
        restriction = requirement(parent, skill["requirement"]) if parent.casefold() not in access and (
            not parts["advances"] or parent in gated) else ""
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
            # pp. 92–98. Training settles ordinary prerequisites. Recheck talent gates.
            own = (spec or {}).get("requirement", "")
            path = parent + ":" + name
            if (path.casefold() in access or (subject and (path + ":" + subject).casefold() in access)
                    or parent.casefold() in access and own == skill["requirement"]):
                own = ""
            needs = dict.fromkeys(filter(None, (parent_requirement if not count or parent in gated else "",
                                                requirement(path, own) if not count or path in gated else "")))
            restriction = " ".join(needs)
            label = special_label(parent, name, subject)
            detail = dict(parts, parent=parent, specialisation=name, subject=subject, steps=count)
            aliases = (name,)
            if subject:
                aliases = (f"{name} ({subject})",)
                if subject.casefold() != name.casefold():
                    aliases += (subject,)
            yield Subject("specialisation", selection, label, score, detail,
                          "ask" if restriction else "yes", restriction or None), aliases


def split_selection(text):
    """Unpack an autocomplete choice. The journal still checks ownership."""
    prefix, _, key = text.partition(":")
    if prefix.startswith("@") and key.startswith(("stat:", "skill:", "spec:", "row:")):
        digits = prefix[1:]
        if len(digits) <= 19 and digits.isascii() and digits.isdecimal() and 0 < int(digits) < 2**63:
            return int(digits), key
    return None, text


def _choice_label(subject, sheet, value, number=None):
    suffix = f" ({value if value is not None else '—'})"
    if number is not None:
        suffix = f" #{number}" + suffix
    room = 100 - len(suffix) - len(" · ")
    if len(subject) + len(sheet) > room:
        width = max(room // 2, room - len(sheet))
        if len(subject) > width:
            left = width // 2
            subject = subject[:left] + "…" + subject[-(width - left - 1):]
        if len(sheet) > room - len(subject):
            sheet = fit(sheet, room - len(subject), separators=())
    return f"{subject} · {sheet}{suffix}"


def finished_sheets(tx, user):
    return tx.execute("""
        SELECT character_id, name FROM live_characters JOIN im_sheets USING(character_id)
        WHERE owner=? AND finished=1 AND variant='im' ORDER BY character_id
    """, (user,))


def _across_sheets(tx, query, viewer, place, purpose):
    matches = []
    counts = Counter()
    for character, sheet in finished_sheets(tx, viewer.user):
        owner = Viewer(viewer.user, character)
        sheet_match = query in sheet.casefold()
        for item, aliases in _subjects(tx, character, owner, place, purpose):
            names = [name.casefold() for name in (item.label, *aliases)]
            if query in names:
                rank = 0
            elif any(name.startswith(query) for name in names):
                rank = 1
            elif any(query in name for name in names):
                rank = 2
            elif sheet_match:
                rank = 3
            else:
                continue
            label = _choice_label(item.label, sheet, item.value)
            counts[label] += 1
            matches.append((rank, names[0], character, sheet, item, label))
    matches.sort(key=lambda match: match[:2])
    choices = []
    for _, _, character, sheet, item, label in matches[:25]:
        if counts[label] > 1:
            label = _choice_label(item.label, sheet, item.value, character)
        # A 19-digit ID plus the longest subject key fits in 91 characters.
        choices.append(Suggestion(f"@{character}:{item.key}", label, None))
    return tuple(choices)


def suggest_subjects(tx, text, viewer, place, character, rules, purpose):
    query = text.strip().casefold()
    if character is None:
        return _across_sheets(tx, query, viewer, place, purpose)
    if not tx.execute("""
        SELECT 1 FROM live_characters JOIN im_sheets USING(character_id)
        WHERE character_id=? AND owner=? AND finished=1
    """, (character, viewer.user)).fetchone():
        return ()
    return matching(tx, query, viewer, place, character, purpose)


def matching(tx, query, viewer, place, character, purpose):
    """Subject choices after the caller has established owner or cast access."""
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
            if spec and spec["subject"] and valid_topic(subject):
                return replace(item, label=special_label(parent, name, subject),
                               parts=dict(item.parts, subject=subject))
    return None


def target_problem(call, character, target):
    """Check before resolving the attacker's skill and again on a prepared start under the write lock."""
    if character == target:
        return Msg("attack_self")
    if type(target) is int:
        row = call.tx.execute(f"""
            SELECT c.owner, c.name, k.character_id, k.channel, EXISTS (
                SELECT 1 FROM tests WHERE character_id=c.character_id AND channel=? AND {PUBLIC_TEST})
            FROM live_characters c LEFT JOIN im_combatants k USING(character_id) WHERE c.character_id=?
        """, (call.channel, target)).fetchone()
        if row:
            owner, name, card, channel, seated = row
            if owner == call.actor and (why := creation.busy(call.tx, target)):
                return why
            if combatants.card(call.tx, character) and call.campaign:
                from imbot import cast  # cast uses the roll history
                if linked_to_campaign(call.tx, call.channel, call.campaign) and (
                        combatants.campaign(call.tx, target) == call.campaign if card else
                        cast.eligible(call.tx, call.campaign, target)):
                    return None
            if (card and channel == call.channel) or (not card and seated):
                if not creation.active(call.tx, target):
                    return None
            elif not card and owner == call.actor:
                return Msg("attack_seat_sheet", name=escape_markdown(name))
    # Keep the same answer for an absent number and another player's unseated sheet.
    return Msg("camp_attack_target" if linked_channel(call.tx, call.channel) else "attack_no_target")


def resolve_subject(call, text, character, number, purpose):
    action = getattr(call, "action", None)
    if why := creation.busy(call.tx, character):
        return Outcome("refused", why)
    if action and "card_value" in action.data.get("options", {}):
        from imbot import effects
        options = action.data["options"]
        value = options["card_value"]
        if ("due" not in options or type(value) is not int or not 1 <= value <= 999
                or not combatants.card(call.tx, character) or text != options["due"].get("test")):
            return Outcome("refused", Msg("care_invalid"))
        return Subject("card", text, effects.subject_label(text), value, {"kind": "ordinary"})
    if action and action.contest == "named":
        if why := target_problem(call, character, action.data["options"].get("target")):
            return Outcome("refused", why)
        if combatants.card(call.tx, character):
            row = next((w for w in gear_sheet.weapons(call.tx, character)
                        if w["weapon_id"] == action.data["options"].get("weapon")), None)
            if row and (item := card_profiles.weapon_subject(call.tx, character, row)):
                return item
            return Outcome("refused", Msg("attack_weapon"))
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
    if action and "due" in action.data.get("options", {}) and text.startswith("spec:"):
        # A trained specialisation is keyed by its sheet row instead of the printed topic.
        _, parent, name = text.split(":", 2)
        query = special_label(parent, name, "").casefold()
    for alias, target in content().talents.aliases.items():
        plain = alias.replace(":", " (") + (")" if ":" in alias else "")
        if query in (alias.casefold(), plain.casefold()):
            parent, _, name = target.partition(":")
            query = (special_label(parent, name, "") if name else parent).casefold()
            break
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
    if item.kind == "specialisation" and item.parts["subject"] and item.restriction:
        topic = ":".join(item.parts[k] for k in ("parent", "specialisation", "subject"))
        if topic.casefold() in talents.grants(talents.rows(call.tx, character)):
            item = replace(item, rollable="yes", restriction=None)
    if item.value is None:
        if action and action.data.get("options", {}).get("concealed"):
            return Outcome("refused", Msg("secret_blank"))
        name = content().characteristics[item.parts["characteristic"]]
        return Outcome("refused", Msg("roll_blank", name=name))
    if not call.tx.execute("SELECT finished FROM im_sheets WHERE character_id=?", (character,)).fetchone()[0]:
        return Outcome("refused", Msg("roll_draft"))
    return item
