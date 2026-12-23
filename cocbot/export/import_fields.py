"""Recognize the two sheet layouts and decode individual fields and flowing text."""
from __future__ import annotations

import re
from typing import List, Mapping, Optional, Sequence

from cocbot.campaigns import carried
from engine.text.limits import fit

VALUE_MAX = 4000                 # characters read from one field
SHOWN_MAX = 60                   # characters of a typed text quoted back in a note

CHARS = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")

# which sheet it is: fields only that sheet has (the export's FIXED and SLOTS: the Pulp sheet's four extra skills, its
# archetype and talents boxes; the standard sheet's Anthropology, third language line and fourth custom line)
SIGNATURE = {"pulp": ("investigator_archetype", "investigator_talents", "skill_computer_use", "skill_read_lips"),
             "standard": ("skill_anthropology", "skill_language_other_3", "skill_custom_4")}
COMMON = ("investigator_name", "characteristic_str", "characteristic_edu", "attribute_hit_point_max",
          "skill_spot_hidden", "skill_credit_rating")
CURRENT = {"hp": "attribute_hit_point_current", "mp": "attribute_magic_points_current",
           "san": "attribute_sanity_current", "luck": "attribute_luck_current"}
LUCK_STARTING = "attribute_luck_starting"

# values the sheet prints that the bot derives: compared, never imported (key -> field)
PRINTED = {"hp_max": "attribute_hit_point_max", "mp_max": "attribute_magic_points_max",
           "damage_bonus": "attribute_damage_bonus", "build": "attribute_build", "move": "attribute_move",
           "san_max": "attribute_sanity_max", "san_start": "attribute_sanity_starting"}

# Both sheets share the export's field map. The two causes of Unconscious share one box.
MARK_FIELDS = tuple(dict.fromkeys(carried.PDF_BOXES.values()))

# a named line's family: a name typed there without its family is read as that family's specialization
SLOT_FAMILY = {"language_other": "language_foreign", "art_craft": "art_craft", "science": "science",
               "fighting": "fighting", "firearms": "firearms", "pilot": "pilot", "survival": "survival"}
WEAPON_PARTS = (("damage", "damage"), ("number_of_attacks", "attacks"), ("range", "weapon_range"), ("ammo", "ammo"),
                ("malfunction", "malfunction"))


# --- reading the file -------------------------------------------------------------------------------------------

def _plain(value: object, keep: int = VALUE_MAX) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    return str(value)[:keep]


def place(fld: str) -> str:
    """Where a field is on the sheet, in a few words (English, as the sheet is)."""
    return re.sub(r"^(skill|investigator|attribute|background|resources|characteristic)_", "", fld).replace("_", " ")


def is_on(value: object) -> bool:
    return str(value or "").strip().lstrip("/").casefold() not in ("", "off", "no", "false", "0")


def kind_of(fields: Mapping[str, object]) -> Optional[str]:
    """"pulp" or "standard" by the fields the file has (SIGNATURE, COMMON); None: neither sheet."""
    names = set(fields)
    if not set(COMMON) <= names:
        return None
    if set(SIGNATURE["pulp"]) <= names:
        return "pulp"
    if set(SIGNATURE["standard"]) <= names:
        return "standard"
    return None


def _text(fields: Mapping[str, object], name: str) -> str:
    return " ".join(_plain(fields.get(name)).split()) if name in fields else ""


def _para(fields: Mapping[str, object], name: str) -> str:
    return _plain(fields.get(name)).strip()


def _join_flow(fields: Mapping[str, object], names: Sequence[str]) -> str:
    """Text the export ran over two boxes (pdf_layout._split_flow cuts at a space, or between characters in text
    without spaces), put back together."""
    parts = [_para(fields, n) for n in names]
    parts = [p for p in parts if p]
    if len(parts) < 2:
        return parts[0] if parts else ""
    # the export cuts between characters only in text without spaces (Chinese); text a player typed into
    # each box is joined with a space, never run together
    out = parts[0]
    for p in parts[1:]:
        out += "" if _cjk(out[-1]) and _cjk(p[0]) else " "
        out += p
    return out


def _cjk(ch: str) -> bool:
    n = ord(ch)
    return 0x2E80 <= n <= 0x9FFF or 0xF900 <= n <= 0xFAFF or 0xFF00 <= n <= 0xFFEF


def talent_texts(box: str) -> List[str]:
    """The Talents box as one text per talent. The export writes one a line ("Gadget: Jet Pack, Lucky");
    on a line, commas and semicolons separate talents only before a choice's colon: what follows the colon is that
    talent's choice, whole (a choice that may hold another talent's name is warned of: _talents)."""
    out: List[str] = []
    for line in box.splitlines():
        line = " ".join(line.split())
        head, colon, choice = line.partition(":")
        parts = [p.strip() for p in re.split(r"[;,]", head)]
        if colon:
            parts[-1] = f"{parts[-1]}: {choice.strip()}"
        out += [p for p in parts if p]
    return out


def _short(text: object) -> str:
    s = " ".join(str(text or "").split())
    return fit(s, SHOWN_MAX, separators=())
