"""Skill specializations: Language (French), Pilot (Aircraft), Survival (Arctic), Lore (Dream).

A specialization is an ordinary row of ``skill_defs`` made the first time a player names it, so every
reader of skill definitions (points, occupation picks, the sheet, the creation panel, /check) treats it
as a skill. Its key is ``<parent>__<slug>``; it copies the parent's category, base, derivation and
ruleset and records ``parent_key`` and ``spec_label`` (migration 104). Definitions are shared: a
specialization one player named is offered to every player.

The family's own skill (``language_foreign``, ``pilot``, ``survival``, ``lore``) stays in the catalogue
as the "name one" entry: it cannot gain creation points (cocbot.occupations.rules) and a fixed
occupation slot naming it is a choice the hero has to make. docs/PULP.md "Specializations".
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import unicodedata
from typing import Dict, List, Optional, Tuple

from cocbot.characters.service import ValidationError
from cocbot.i18n import Msg

# parent key -> (English family name used in "<Family> (<Label>)", short form for narrow tables,
# suggestions: names from the books only; Keeper Rulebook p. 56 marks the families)
FAMILIES: Dict[str, Tuple[str, str, Tuple[str, ...]]] = {
    "language_foreign": ("Language", "Lang", ()),                                       # pp. 66-67: no list
    "pilot": ("Pilot", "Pilot", ("Aircraft", "Boat", "Dirigible", "Balloon")),          # pp. 71-72
    "survival": ("Survival", "Surv", ("Desert", "Sea", "Arctic")),                      # p. 77
    "lore": ("Lore", "Lore", ("Dream", "Necronomicon", "UFO", "Vampire", "Werewolf", "Yaddithian")),  # pp. 68-69
}
LABEL_MAX = 24
CHILDREN_MAX = 200                     # per family
SEP = "__"
_REFUSED = set("*_~|`>#@:") | set("()[]{}<>（）【】「」『』〔〕《》〈〉")


def is_family(key: Optional[str]) -> bool:
    """Whether ``key`` is a family's own (generic) skill, the one that has to be named."""
    return key in FAMILIES


def family_of(key: Optional[str]) -> Optional[str]:
    """The family a specialization key belongs to, from the key alone (``language_foreign__french`` ->
    ``language_foreign``); None for any other key, the family's own skill included."""
    if not key or SEP not in key:
        return None
    parent = key.split(SEP, 1)[0]
    return parent if parent in FAMILIES else None


def suggestions(parent_key: str) -> Tuple[str, ...]:
    return FAMILIES[parent_key][2] if parent_key in FAMILIES else ()


def family_name(parent_key: str) -> str:
    return FAMILIES[parent_key][0]


def short_name(parent_key: str) -> str:
    return FAMILIES[parent_key][1]


def clean_label(text: object) -> str:
    """The label as stored: trimmed, inner spaces collapsed, first letter upper-cased, 1 to 24
    characters. Refuses line breaks and the characters Discord or the "<Family> (<Label>)" name would
    misread. Raises ValidationError with a catalogue message."""
    raw = str(text or "")
    if "\n" in raw or "\r" in raw:
        raise ValidationError(Msg("spec_label_newline"))
    label = " ".join(raw.split())
    if not label:
        raise ValidationError(Msg("spec_label_empty"))
    bad = sorted({ch for ch in label if ch in _REFUSED})
    if bad:
        raise ValidationError(Msg("spec_label_chars", chars=" ".join(bad)))
    if len(label) > LABEL_MAX:
        raise ValidationError(Msg("spec_label_long", n=len(label), max=LABEL_MAX))
    return label[0].upper() + label[1:]


def slug(label: str) -> str:
    """Key part of a label: lower-case ASCII letters and digits joined by single underscores (accents
    dropped); a label with none of them is "u" plus a short hash of its lower-cased text, so it stays
    the same every time it is typed."""
    plain = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode("ascii").lower()
    out = re.sub(r"[^a-z0-9]+", "_", plain).strip("_")
    if out:
        return out
    digest = hashlib.sha1(" ".join(label.split()).casefold().encode("utf-8")).hexdigest()[:8]
    return "u" + digest


def key_for(parent_key: str, label: str) -> str:
    return f"{parent_key}{SEP}{slug(label)}"


def ensure(conn: sqlite3.Connection, parent_key: str, label: object) -> str:
    """The key of ``parent_key``'s specialization named ``label``: the existing one whose slug matches
    (whatever its spelling), or a new definition with its names and aliases, written and committed in
    one transaction. Two requests naming the same one at once get the same row."""
    if not is_family(parent_key):
        raise ValidationError(Msg("spec_not_family"))
    text = clean_label(label)
    key = key_for(parent_key, text)
    if conn.execute("SELECT 1 FROM skill_defs WHERE key = ?", (key,)).fetchone():
        return key
    parent = conn.execute("SELECT category_key, base, is_derived, derived_formula, ruleset FROM skill_defs "
                          "WHERE key = ?", (parent_key,)).fetchone()
    if parent is None:
        raise ValidationError(Msg("spec_not_family"))
    count = conn.execute("SELECT COUNT(*) FROM skill_defs WHERE parent_key = ?", (parent_key,)).fetchone()[0]
    if count >= CHILDREN_MAX:
        raise ValidationError(Msg("spec_too_many", n=CHILDREN_MAX, skill=parent_key))
    zh_parent = conn.execute("SELECT i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id "
                             "WHERE sd.key = ? AND i.lang = 'zh'", (parent_key,)).fetchone()
    en = f"{family_name(parent_key)} ({text})"
    zh = f"{zh_parent[0] if zh_parent else family_name(parent_key)} ({text})"
    try:
        conn.execute("INSERT OR IGNORE INTO skill_defs (key, category_key, base, is_derived, derived_formula, "
                     "ruleset, parent_key, spec_label) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (key, parent["category_key"], parent["base"], parent["is_derived"], parent["derived_formula"],
                      parent["ruleset"], parent_key, text))
        skill_id = conn.execute("SELECT skill_id FROM skill_defs WHERE key = ?", (key,)).fetchone()[0]
        for lang, name in (("en", en), ("zh", zh)):
            conn.execute("INSERT OR IGNORE INTO skill_def_i18n (skill_id, lang, name) VALUES (?, ?, ?)",
                         (skill_id, lang, name))
            for alias in dict.fromkeys((name, name.replace(" (", "(", 1))):
                conn.execute("INSERT OR IGNORE INTO skill_def_aliases (lang, alias, skill_id) VALUES (?, ?, ?)",
                             (lang, alias, skill_id))
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    return key


def parent_of(conn: sqlite3.Connection, key: str) -> Optional[str]:
    """The stored parent of a specialization; None for any other skill."""
    row = conn.execute("SELECT parent_key FROM skill_defs WHERE key = ?", (key,)).fetchone()
    return row[0] if row is not None and row[0] else None


def children(conn: sqlite3.Connection, parent_key: str) -> List[Tuple[str, str]]:
    """(key, label) of every specialization of ``parent_key`` anyone has named, by label."""
    return [(r[0], r[1]) for r in conn.execute(
        "SELECT key, spec_label FROM skill_defs WHERE parent_key = ? ORDER BY spec_label COLLATE NOCASE, key",
        (parent_key,))]


def held(conn: sqlite3.Connection, investigator_id: int) -> List[str]:
    """The specializations one investigator holds: picked for an occupation slot, holding points of any
    budget, or with a value on the sheet. The lists about one investigator add these (docs/PULP.md)."""
    return [r[0] for r in conn.execute(
        """
        SELECT key FROM skill_defs WHERE parent_key IS NOT NULL AND key IN (
          SELECT skill_key FROM investigator_occupation_picks WHERE investigator_id = ?
          UNION SELECT skill_key FROM investigator_skill_points WHERE investigator_id = ?
          UNION SELECT skill_key FROM investigator_skills WHERE investigator_id = ?)
        ORDER BY key
        """, (investigator_id, investigator_id, investigator_id))]


def name_options(conn: sqlite3.Connection, parent_key: str, investigator_id: Optional[int] = None,
                 limit: int = 25) -> List[Tuple[str, Optional[str]]]:
    """What the naming screen offers for a family, at most ``limit``: (label, key) for the
    specializations already named (the investigator's own first), then (label, None) for the book's
    suggestions not named yet. No label twice."""
    mine = set(held(conn, investigator_id)) if investigator_id is not None else set()
    existing = children(conn, parent_key)
    existing.sort(key=lambda kl: (kl[0] not in mine,))
    out: List[Tuple[str, Optional[str]]] = [(label, key) for key, label in existing]
    seen = {key for key, _ in existing}
    for s in suggestions(parent_key):
        if key_for(parent_key, s) not in seen:
            out.append((s, None))
            seen.add(key_for(parent_key, s))
    return out[:limit]


__all__ = ["CHILDREN_MAX", "FAMILIES", "LABEL_MAX", "children", "clean_label", "ensure", "family_name", "family_of",
           "held", "is_family", "key_for", "name_options", "parent_of", "short_name", "slug", "suggestions"]
