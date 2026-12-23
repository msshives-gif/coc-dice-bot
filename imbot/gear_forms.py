"""What is typed into a gear form, read field by field: each field's parser, and the refusal a field gets.

Nothing here writes. imbot/gear_changes.py saves the row once every field and the row as a whole pass.
"""
from __future__ import annotations

from engine.text.i18n import render
from engine.text.post_text import escape_markdown

from imbot import gear, gear_sheet as gs
from imbot.content import content
from imbot.gear_content import DICE, parse_trait, trait_problem
from imbot.subjects import find_name, specialisation

NUMBER_LIMIT = 10**9
UNKNOWN = "?"  # an ammunition name on no list; ids never start with it


class FormError(ValueError):
    def __init__(self, code, **params):
        super().__init__(code)
        self.code, self.params = code, params


def _typed(edit):
    if edit.op == "clear":
        return ""
    if edit.op != "set" or not isinstance(edit.value, str):
        raise FormError("sheet_invalid")
    text = edit.value.strip()
    if len(text) > 400 or not text.isprintable():
        raise FormError("gear_text", field=render("field_" + edit.key))
    return text


def _whole(text, key, low=0, high=NUMBER_LIMIT, empty=False):
    if not text and empty:
        return None
    if not (text.isdecimal() and text.isascii() and low <= int(text) <= high):
        raise FormError("gear_number", field=render("field_" + key), low=low, high=high)
    return int(text)


def _line(text, key, limit):
    if len(text) > limit:
        raise FormError("gear_text_long", field=render("field_" + key), limit=limit)
    return text


def _name_text(text, key):
    if not text or len(text) > 70 or ":" in text:
        raise FormError("gear_name")
    return text


def _skill(text):
    """"Skill" or "Skill (Specialisation)", both as listed; nothing else is read."""
    if not text:
        return "", ""
    base, bracket, rest = text.partition("(")
    skill = find_name(content().skills, base)
    if not skill or (bracket and not rest.rstrip().endswith(")")):
        raise FormError("gear_skill")
    if not bracket:
        return skill, ""
    spec = specialisation(content().skills[skill], rest.rstrip()[:-1].strip())
    if not spec:
        raise FormError("gear_skill")
    return skill, spec["name"]


def _type(text):
    if not text:
        return ""
    found = find_name(gs.armoury()["weapon_types"], text)
    if not found:
        raise FormError("gear_type", types=", ".join(gs.armoury()["weapon_types"]))
    return found


def _short(text):
    """A characteristic by short name or name, with or without a trailing B, as in "Str" or "StrB"."""
    text = text.strip()
    for short, name in content().characteristics.items():
        if text.casefold() in (short.casefold(), name.casefold(), short.casefold() + "b"):
            return short
    raise FormError("gear_damage_typed")


def _damage(text):
    if text in ("", "-", "–", "—"):
        return None, ""
    number, plus, extra = text.partition("+")
    number = number.strip()
    if not (number.isdecimal() and number.isascii() and int(number) <= 1000) or (plus and not extra.strip()):
        raise FormError("gear_damage_typed")
    return int(number), ",".join(dict.fromkeys(_short(part) for part in extra.split("/"))) if extra else ""


def _range(text):
    if not text:
        return ""
    found = find_name(gs.armoury()["ranges"], text)
    if not found:
        raise FormError("gear_range", ranges=", ".join(gs.armoury()["ranges"]))
    return found


def _traits(text):
    out, data = [], gs.armoury()
    for part in gear.names(text):
        problem = trait_problem(part, {n.casefold(): r for n, r in data["traits"].items()}, content().conditions,
                                data["ranges"])
        if problem:
            raise FormError("gear_trait_typed", trait=escape_markdown(part), problem=problem)
        name, parameter = parse_trait(part)
        name = find_name(data["traits"], name)
        takes = data["traits"][name]["takes"]
        if takes == "condition":
            parameter = find_name(content().conditions, parameter)
        elif takes == "range":
            parameter = find_name(data["ranges"], parameter)
        out.append(f"{name} ({parameter})" if parameter else name)
    if len({parse_trait(t)[0] if data["traits"][parse_trait(t)[0]]["takes"] == "rating" else t for t in out}) != len(out):
        raise FormError("gear_trait_twice")
    return ", ".join(out)


def _qualities(text):
    """Listed names. Only a quality the list says repeats may be given twice (p. 122)."""
    data, out = gs.armoury()["qualities"], []
    for part in gear.names(text):
        found = find_name(data, part)
        if not found:
            raise FormError("gear_quality", name=escape_markdown(part), listed=", ".join(data))
        if found in out and not data[found]["repeats"]:
            raise FormError("gear_quality_once", name=escape_markdown(found))
        out.append(found)
    return ", ".join(out)


def _modifications(text):
    data, out = gs.armoury()["modifications"], []
    by_name = {row["name"].casefold(): key for key, row in data.items()}
    for part in gear.names(text):
        key = by_name.get(part.casefold())
        if not key:
            raise FormError("gear_modification", name=escape_markdown(part),
                            listed="; ".join(row["name"] + (f" ({row['fits'].rstrip('.')})" if row["fits"] else "")
                                             for row in data.values()))
        out.append(key)
    out = list(dict.fromkeys(out))
    for kind in ("sight", "combat"):
        # p. 137: one sight and one combat attachment; support attachments only once each.
        if sum(data[key]["kind"] == kind for key in out) > 1:
            raise FormError("gear_one_" + kind)
    return ",".join(out)


def _ammunition(text):
    """A listed ammunition, or a listed explosive for a launcher; checked against the weapon afterwards."""
    if not text:
        return ""
    data = gs.armoury()
    for rows in (data["ammunition"], data["weapons"]):
        key = next((k for k, row in rows.items() if row["name"].casefold() == text.casefold()), None)
        if key:
            return key
    return UNKNOWN + text  # refused in _check_weapon, which knows what this weapon takes


def _areas(text):
    out = []
    for part in gear.names(text):
        found = find_name(gs.armoury()["armour_areas"], part)
        if not found:
            raise FormError("gear_areas", areas=", ".join(gs.armoury()["armour_areas"]))
        out.append(found)
    return ", ".join(dict.fromkeys(out))


def _weights(text):
    """"2 (3)": worn and carried. One number is the worn weight; carried counts one more (p. 122)."""
    worn, bracket, carried = text.partition("(")
    if bracket and not carried.rstrip().endswith(")"):
        raise FormError("gear_number", field=render("field_a_encumbrance"), low=0, high=100)
    worn = _whole(worn.strip(), "a_encumbrance", 0, 100)
    carried = _whole(carried.rstrip()[:-1].strip(), "a_encumbrance", worn, 100) if bracket else worn + 1
    return worn, carried


def _rend(text):
    out = []
    for part in (p.strip() for p in text.split(";") if p.strip()):
        name, _, number = part.rpartition(" ")
        place = find_name(content().hit_locations, name)
        if not place or not (number.isdecimal() and number.isascii() and 0 < int(number) <= 100):
            # The example names this installation's own locations, so it is always one the field accepts.
            raise FormError("gear_rend_typed", example=escape_markdown("; ".join(
                f"{where} {amount}" for where, amount in zip(content().hit_locations, (2, 1)))))
        out.append(f"{place} {int(number)}")
    return "; ".join(out)


def _field(text):
    if not text:
        return "", None
    dice, slash, overload = text.partition("/")
    dice = dice.strip().lower()
    if not DICE.fullmatch(dice) or not slash or not overload.strip().isdecimal():
        raise FormError("gear_field_typed")
    return dice, _whole(overload.strip(), "a_field", 1, 1000)


PARSE = {
    "w_name": ("name", _name_text), "w_type": ("type", lambda t, k: _type(t)),
    "w_skill": (("skill", "specialisation"), lambda t, k: _skill(t)),
    "w_damage": (("damage", "bonus"), lambda t, k: _damage(t)), "w_range": ("range", lambda t, k: _range(t)),
    "w_magazine": ("magazine", lambda t, k: _whole(t, k, 1, 1000, empty=True)),
    "w_traits": ("traits", lambda t, k: _traits(t)), "w_qualities": ("qualities", lambda t, k: _qualities(t)),
    "w_modifications": ("modifications", lambda t, k: _modifications(t)),
    "w_encumbrance": ("encumbrance", lambda t, k: _whole(t, k, 0, 100)), "w_note": ("note", lambda t, k: _line(t, k, 200)),
    "w_loaded": ("loaded", lambda t, k: _whole(t, k, 0, 4000, empty=True)),
    "w_spares": ("spares", lambda t, k: _whole(t, k, 0, 1000)),
    "w_ammunition": ("ammunition", lambda t, k: _ammunition(t)),
    "w_quantity": ("quantity", lambda t, k: _whole(t, k, 0, 1000)),
    "a_name": ("name", _name_text), "a_areas": ("areas", lambda t, k: _areas(t)),
    "a_armour": ("armour", lambda t, k: _whole(t, k, 0, 100, empty=True)),
    "a_encumbrance": (("worn_encumbrance", "carried_encumbrance"), lambda t, k: _weights(t)),
    "a_traits": ("traits", lambda t, k: _traits(t)), "a_qualities": ("qualities", lambda t, k: _qualities(t)),
    "a_rend": ("rend", lambda t, k: _rend(t)), "a_field": (("protection", "overload"), lambda t, k: _field(t)),
    "a_note": ("note", lambda t, k: _line(t, k, 200)),
    "g_name": ("name", _name_text), "g_quantity": ("quantity", lambda t, k: _whole(t, k, 0, 1000)),
    "g_encumbrance": ("encumbrance", lambda t, k: _whole(t, k, 0, 100)), "g_note": ("note", lambda t, k: _line(t, k, 200)),
}
