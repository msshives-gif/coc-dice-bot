"""Skill specializations: Language (French), Pilot (Aircraft), Survival (Arctic), Lore (Dream), Art/Craft
(Pottery), Science (Linguistics), Fighting (Bayonet), Firearms (Crossbow), and a custom skill on no list
("Etiquette", the family Custom skill, shown under its own name).

A specialization is an ordinary row of ``skill_defs`` (migration 104: ``parent_key``, ``spec_label``), so every
reader of skill definitions (points, occupation picks, the sheet, the creation panel, /check) treats it
as a skill. It copies the parent's category, base, derivation and ruleset. Definitions are shared: one
another player uses is offered to every player.

A definition exists only while something uses it (docs/PULP.md "Specializations"): naming one writes
nothing; the service call that saves the pick, the points or the value that uses it calls ``ensure`` in its
own transaction, and every writer that can remove a use calls ``drop_unused`` before it commits. A use
is a row holding the key in ``investigator_occupation_picks``, ``investigator_skill_points``,
``investigator_skills``, ``investigator_weapons`` or ``investigator_ticks`` (for any investigator); roll history keeps
its own text and is not a use.

Identity: two labels name the same specialization exactly when their normal forms (``normal_form``) are
equal; the key is derived from the normal form alone (``key_for``). For Art/Craft, Science, Fighting and
Firearms a label with the normal form of a fixed member's name, alias or key ("Photography") is that fixed
skill (``prepare`` returns its key), never a twin; for Custom skill the same holds for any skill.

Bases: a specialization copies its family's base, except that one of a TYPED_BASE family takes the base the
person naming it gives (Custom skill: 01 when none is given). The first definition's base stands for everyone.

The family's own skill (``language_foreign``, ``pilot``, ``lore``) stays in the catalogue
as the "name one" entry: no writer raises it above its base, and a fixed occupation slot naming it is a
choice the hero has to make. Survival can also be trained directly.
"""
from __future__ import annotations

import functools
import hashlib
import sqlite3
import unicodedata
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from engine.errors import ValidationError
from engine.storage.one_tx import one_tx
from engine.text.i18n import Msg, render

# parent key -> (English family name used in "<Family> (<Label>)", short form for narrow tables,
# suggestions: names from the books only; Keeper Rulebook p. 56 marks the families)
FAMILIES: Dict[str, Tuple[str, str, Tuple[str, ...]]] = {
    "language_foreign": ("Language", "Lang", ()),                                       # pp. 66-67: no list
    "pilot": ("Pilot", "Pilot", ("Aircraft", "Boat", "Dirigible", "Balloon")),          # pp. 71-72
    "survival": ("Survival", "Surv", ("Desert", "Sea", "Arctic")),                      # p. 77
    "lore": ("Lore", "Lore", ("Dream", "Necronomicon", "UFO", "Vampire", "Werewolf", "Yaddithian")),  # pp. 68-69
    # migration 113: the fixed members stay their own skills (category FIXED_CATEGORY)
    "art_craft": ("Art/Craft", "Art", ()),                                               # p. 58
    "science": ("Science", "Sci", ()),                                                   # p. 73
    "fighting": ("Fighting", "Fight", ()),                                               # p. 64
    "firearms": ("Firearms", "Guns", ()),                                                # p. 64
    "custom_skill": ("Custom skill", "Custom", ()),     # a skill on no list: shown under its own name (BARE)
}
CUSTOM = "custom_skill"
BARE = frozenset({CUSTOM})
# family -> the category of its fixed members: a label naming one of them leads to it (module docstring)
FIXED_CATEGORY: Dict[str, str] = {"art_craft": "craft", "science": "science", "fighting": "combat",
                                  "firearms": "shooting"}
# family -> the base used when the person naming a new one gives none (None: a base must be given). Ours:
# the book gives these no single base (docs/PULP.md "Specializations").
TYPED_BASE: Dict[str, Optional[int]] = {"fighting": None, "firearms": None, CUSTOM: 1}
BASE_MAX = 99
LABEL_MAX = 24
KEY_MAX = 64
CHILDREN_MAX = 200                     # per family, counting definitions in use
SEP = "__"
_REFUSED = set("*_~|`>#@:") | set("()[]{}<>（）【】「」『』〔〕《》〈〉")
_OPEN, _CLOSE = "(（", ")）"
NAME_INPUT_MAX = 100
# Letters and symbols that show nothing (Hangul fillers, the blank braille pattern): refused wherever they
# appear, like control and format characters (docs/PULP.md "Specializations").
_BLANK = frozenset(chr(c) for c in (0x115F, 0x1160, 0x3164, 0xFFA0, 0x2800))
# Scripts whose accents fold away in the identity rule; marks on any other script carry meaning and stay.
_FOLDED_SCRIPTS = ("LATIN ", "GREEK ", "CYRILLIC ")

# A use of a specialization: a row holding its key for any investigator (module docstring): a value, points, an
# occupation pick, a weapon naming it (migration 112) or an improvement tick on it (migration 114).
_USED = ("SELECT skill_key FROM investigator_occupation_picks UNION SELECT skill_key FROM investigator_skill_points "
         "UNION SELECT skill_key FROM investigator_skills UNION SELECT skill_key FROM investigator_weapons "
         "UNION SELECT skill_key FROM investigator_ticks")


def is_family(key: Optional[str]) -> bool:
    """Whether ``key`` is a family's own (generic) skill, including Survival."""
    return key in FAMILIES


def needs_name(key: Optional[str]) -> bool:
    """Survival is both a family and a skill that can take points on its own."""
    return is_family(key) and key != "survival"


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


# --- identity -----------------------------------------------------------------------------------

def normal_form(text: object) -> str:
    """The one identity rule for names: NFKC, case-folded, combining marks removed where they sit on a
    Latin, Greek or Cyrillic letter (kept on every other script: ガ is not カ), control and format characters
    dropped, and every run of spaces and punctuation made one space."""
    return _normal_form(str(text or ""))


@functools.lru_cache(maxsize=8192)
def _normal_form(text: str) -> str:
    s = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold())
    kept = []
    base = ""                                  # the letter the next combining mark sits on
    for ch in s:
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cf"):
            continue
        if cat in ("Mn", "Me"):
            if not unicodedata.name(base, "").startswith(_FOLDED_SCRIPTS):
                kept.append(ch)
            continue
        base = ch
        kept.append(" " if cat[0] in "PZ" or ch.isspace() else ch)
    return " ".join(unicodedata.normalize("NFC", "".join(kept)).split())


def slug(label: str, parent_key: str = "language_foreign") -> str:
    """Key part of a label, from its normal form alone: the normal form with spaces as underscores when it
    is only ASCII letters, digits and single spaces and the key stays within KEY_MAX characters; otherwise
    "_" and a fixed-length hash of the normal form (a readable part never starts with "_")."""
    nf = normal_form(label)
    readable = nf.replace(" ", "_")
    if nf and all(c.isascii() and (c.isalnum() or c == " ") for c in nf) \
            and len(parent_key) + len(SEP) + len(readable) <= KEY_MAX:
        return readable
    return "_" + hashlib.sha256(nf.encode("utf-8")).hexdigest()[:16]


def key_for(parent_key: str, label: str) -> str:
    return f"{parent_key}{SEP}{slug(label, parent_key)}"


def clean_label(text: object) -> str:
    """The label as stored: the player's spelling, trimmed, with runs of spaces (a tab too) made one space
    and nothing else changed (no change of case). Refused, with a catalogue message: line breaks, control
    and format characters (zero-width and direction marks) and the blank letters (_BLANK) anywhere, the
    characters Discord or the "<Family> (<Label>)" name would misread, a name with no letter or digit, and
    a stored form longer than LABEL_MAX characters."""
    raw = str(text or "")
    if "\n" in raw or "\r" in raw:
        raise ValidationError(Msg("spec_label_newline"))
    if any((unicodedata.category(ch) in ("Cc", "Cf") and ch not in " \t") or ch in _BLANK for ch in raw):
        raise ValidationError(Msg("spec_label_invisible"))
    label = " ".join(raw.split())
    if not label:
        raise ValidationError(Msg("spec_label_empty"))
    bad = sorted({ch for ch in label if ch in _REFUSED})
    if bad:
        raise ValidationError(Msg("spec_label_chars", chars=" ".join(bad)))
    if not any(unicodedata.category(ch)[0] in "LN" for ch in label):
        raise ValidationError(Msg("spec_label_no_letter"))
    if len(label) > LABEL_MAX:
        raise ValidationError(Msg("spec_label_long", n=len(label), max=LABEL_MAX))
    return label


def spec_name(conn: sqlite3.Connection, parent_key: str, label: str, lang: str = "en") -> str:
    """The one display name of a specialization for a viewer's language: the family's name in that
    language, then the stored label in brackets ("Language (French)", "外语 (French)"; "both": the two
    joined with " · " when they differ). Every screen, receipt and title shows this (docs/PULP.md)."""
    if parent_key in BARE:                     # a custom skill: its own name only, in every language
        return label
    en = f"{family_name(parent_key)} ({label})"
    zh_parent = conn.execute("SELECT i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id "
                             "WHERE sd.key = ? AND i.lang = 'zh'", (parent_key,)).fetchone()
    zh = f"{zh_parent[0] if zh_parent else family_name(parent_key)} ({label})"
    return zh if lang == "zh" else (f"{en} · {zh}" if lang == "both" and zh != en else en)


def display_names(conn: sqlite3.Connection, parent_key: str, label: str) -> Dict[str, str]:
    """{"en": ..., "zh": ...} from ``spec_name``: the names ``ensure`` writes, and the names shown for one
    not saved yet."""
    return {lang: spec_name(conn, parent_key, label, lang) for lang in ("en", "zh")}


def carried(conn: sqlite3.Connection, keys: Sequence[str]) -> List[Tuple]:
    """(key, family, stored label) of each defined specialization among ``keys``, with its base as a fourth item
    in a TYPED_BASE family: what a screen carries so that a save after the definition went (its last use
    removed) makes it again with the same base (``ensure_all``), and so that its name can still be shown."""
    out = []
    for key in dict.fromkeys(k for k in keys if family_of(k)):
        row = conn.execute("SELECT parent_key, spec_label, base FROM skill_defs WHERE key = ? "
                           "AND parent_key IS NOT NULL", (key,)).fetchone()
        if row is not None:
            out.append((key, row[0], row[1], row[2]) if row[0] in TYPED_BASE else (key, row[0], row[1]))
    return out


def names_for(conn: sqlite3.Connection, keys: Sequence[str], lang: str,
              pending: Sequence[Tuple[str, str, str]] = (), investigator: object = None) -> Dict[str, str]:
    """``spec_name`` in ``lang`` for each specialization among ``keys`` that is defined, or carried in
    ``pending`` as (key, family, label); with ``investigator``, also Language (Own) with its name
    (``own_language_names``) when it is among ``keys``."""
    have = {p[0]: p for p in carried(conn, keys)}
    for p in pending:
        have.setdefault(p[0], tuple(p))
    out = {k: spec_name(conn, p[1], p[2], lang) for k, p in have.items() if k in keys}
    if OWN_LANGUAGE in keys:
        out.update(own_language_names(conn, investigator, lang))
    return out


# --- the investigator's own language: one skill (language_own, EDU base), a name stored per investigator ----

OWN_LANGUAGE = "language_own"


def own_language_names(conn: sqlite3.Connection, investigator: object, lang: str) -> Dict[str, str]:
    """{"language_own": "Language(Own): English"} in ``lang`` ("both": the two joined with " · " when they
    differ) when the investigator's own language is named; {} otherwise."""
    text = getattr(investigator, "own_language", None)
    if not text:
        return {}
    shown = {}
    for code in ("en", "zh"):
        row = conn.execute("SELECT i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id "
                           "WHERE sd.key = ? AND i.lang = ?", (OWN_LANGUAGE, code)).fetchone()
        shown[code] = render("own_lang_name", code, own=row[0] if row else OWN_LANGUAGE, name=text)
    if lang == "both":
        return {OWN_LANGUAGE: shown["en"] if shown["en"] == shown["zh"] else f"{shown['en']} · {shown['zh']}"}
    return {OWN_LANGUAGE: shown.get(lang, shown["en"])}


def own_language_label(conn: sqlite3.Connection, text: object) -> Optional[str]:
    """The name given to the own language when ``text`` is Language (Own) in either language followed by a
    name in brackets ("Language (Own) (English)", "母语(English)"): the name as stored (``clean_label``'s
    rules). None for any other text."""
    parts = split_name(text)
    if parts is None or not normal_form(parts[1]):
        return None
    names = {normal_form(r[0]) for r in conn.execute(
        "SELECT i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id WHERE sd.key = ? "
        "UNION ALL SELECT a.alias FROM skill_def_aliases a JOIN skill_defs sd ON sd.skill_id = a.skill_id "
        "WHERE sd.key = ?", (OWN_LANGUAGE, OWN_LANGUAGE))}
    if normal_form(parts[0]) not in names:
        return None
    return clean_label(parts[1])


def own_language_twins(conn: sqlite3.Connection, investigator: object, keys: Sequence[str]) -> List[str]:
    """The Language (X) specializations among keys whose name is the investigator's own language by the
    identity rule (Keeper Rulebook pp. 66-67: the own language is Language (Own), not a second foreign one)."""
    if not getattr(investigator, "own_language", None):
        return []
    return [k for k, fam, label, *_ in carried(conn, list(dict.fromkeys(keys)))
            if fam == "language_foreign" and is_own_language_name(investigator, label)]


def own_twin_msg(conn: sqlite3.Connection, investigator: object, key: str, renaming: bool = False) -> Msg:
    """The refusal for own_language_twins' key (renaming: the own language is being named so)."""
    fam, label = next((p[1], p[2]) for p in carried(conn, [key]))
    return Msg("sw_p_own_rename" if renaming else "sw_p_own_twin", name=display_names(conn, fam, label),
               own=getattr(investigator, "own_language", ""))


def is_own_language_name(investigator: object, text: object) -> bool:
    """Whether ``text`` is the investigator's own language's name by the identity rule (``/check English``)."""
    name = getattr(investigator, "own_language", None)
    return bool(name) and normal_form(name) == normal_form(text)


# --- "any Art/Craft" and the like ------------------------------------------------------------------

def slot_families(conn: sqlite3.Connection) -> Dict[str, frozenset]:
    """FIXED_CATEGORY family -> its fixed members (the catalogue's skills of its category). A list naming every
    one of them is "any" of that family (occupation slots, talent choices): it offers the family too."""
    out = {}
    for family, category in FIXED_CATEGORY.items():
        out[family] = frozenset(r[0] for r in conn.execute(
            "SELECT key FROM skill_defs WHERE category_key = ? AND parent_key IS NULL AND key <> ?",
            (category, family)))
    return out


def families_listed(options: Sequence[str], families: Mapping[str, frozenset]) -> List[str]:
    """The families of ``families`` (slot_families) whose fixed members are all in ``options``."""
    have = set(options)
    return [f for f, members in families.items() if members and members <= have]


def prepare(conn: sqlite3.Connection, parent_key: str, label: object) -> Tuple[str, str, bool]:
    """Check a name without writing anything: (key, stored label, whether the definition exists). The
    stored label of an existing definition wins. Raises ValidationError for a refused label, a name or
    alias that belongs to another skill, and a family already holding CHILDREN_MAX in use."""
    if not is_family(parent_key):
        raise ValidationError(Msg("spec_not_family"))
    text = clean_label(label)
    key = key_for(parent_key, text)
    row = conn.execute("SELECT spec_label FROM skill_defs WHERE key = ?", (key,)).fetchone()
    if row is not None:
        return key, (row[0] or text), True
    fixed = existing_skill(conn, parent_key, text)
    if fixed is not None:                      # "Photography" in Art/Craft: that skill, never a twin
        return fixed[0], fixed[1], True
    _refuse_taken(conn, parent_key, key, text)
    live = conn.execute(f"SELECT COUNT(*) FROM skill_defs WHERE parent_key = ? AND key IN ({_USED})",
                        (parent_key,)).fetchone()[0]
    if live >= CHILDREN_MAX:
        raise ValidationError(Msg("spec_too_many", n=CHILDREN_MAX, skill=parent_key))
    return key, text, False


def existing_skill(conn: sqlite3.Connection, parent_key: str, text: object) -> Optional[Tuple[str, str]]:
    """(key, English name) of the skill a label leads to instead of a new specialization: for a FIXED_CATEGORY
    family a fixed member of its category whose name (either language), alias or key has the label's normal
    form; for Custom skill any skill, specializations included by their names (a specialization's bare label is
    refused instead, _refuse_taken: two different skills). None otherwise, and for the other families."""
    if parent_key not in FIXED_CATEGORY and parent_key != CUSTOM:
        return None
    nf = normal_form(text)
    if not nf:
        return None
    where, args = ("sd.parent_key IS NULL AND sd.category_key = ? AND sd.key <> ?",
                   (FIXED_CATEGORY[parent_key], parent_key)) if parent_key in FIXED_CATEGORY else ("1", ())
    rows = conn.execute(
        f"SELECT sd.key, i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id WHERE {where} "
        f"UNION ALL SELECT sd.key, a.alias FROM skill_def_aliases a JOIN skill_defs sd ON sd.skill_id = a.skill_id "
        f"WHERE {where} UNION ALL SELECT sd.key, sd.key FROM skill_defs sd WHERE {where}",
        args * 3)
    for key, name in rows:
        if normal_form(name) == nf:
            en = conn.execute("SELECT i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id "
                              "WHERE sd.key = ? AND i.lang = 'en'", (key,)).fetchone()
            return key, (en[0] if en else key)
    return None


def clean_base(value: object) -> int:
    """A base typed with a new name (TYPED_BASE families): a whole number 0-BASE_MAX."""
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        n = -1
    if isinstance(value, bool) or not 0 <= n <= BASE_MAX:
        raise ValidationError(Msg("spec_base_range", max=BASE_MAX))
    return n


def _refuse_taken(conn: sqlite3.Connection, parent_key: str, key: str, text: str) -> None:
    """Refuse a label whose names would identify another skill: its normal form equals that of the label
    part of another skill's name or alias in this family ("Language(Own)": Own, Ówn, Own.), or a name or
    alias it would create (either language, with or without the space) has the normal form of another
    skill's name, alias or key. Also refused: a custom skill whose label is the bare label of a specialization of
    another family, and the other way round ("Pottery" beside "Art/Craft (Pottery)"): two skills a bare name
    could not tell apart. Compared in Python with ``normal_form``, never with SQL lower()."""
    label_nf = normal_form(text)
    wanted = {normal_form(n) for n in display_names(conn, parent_key, text).values()}
    family = {normal_form(family_name(parent_key))} | {normal_form(r[0]) for r in conn.execute(
        "SELECT i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id WHERE sd.key = ? "
        "UNION ALL SELECT a.alias FROM skill_def_aliases a JOIN skill_defs sd ON sd.skill_id = a.skill_id "
        "WHERE sd.key = ?", (parent_key, parent_key))}
    for other, name in conn.execute(
            "SELECT sd.key, i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id "
            "UNION ALL SELECT sd.key, a.alias FROM skill_def_aliases a JOIN skill_defs sd ON sd.skill_id = a.skill_id "
            "UNION ALL SELECT key, key FROM skill_defs"):
        if other == key:
            continue
        parts = split_name(name)
        if normal_form(name) in wanted or (parts is not None and normal_form(parts[1]) == label_nf
                                           and normal_form(parts[0]) in family):
            raise ValidationError(Msg("spec_label_taken", name=name, skill=other))
    for other_parent, other_label in conn.execute(
            "SELECT parent_key, spec_label FROM skill_defs WHERE parent_key IS NOT NULL AND spec_label IS NOT NULL "
            "AND key <> ?", (key,)):
        if (parent_key == CUSTOM) != (other_parent == CUSTOM) and normal_form(other_label) == label_nf:
            raise ValidationError(Msg("spec_twin_taken", name=text,
                                      skill=display_names(conn, other_parent, other_label)))


def ensure(conn: sqlite3.Connection, parent_key: str, label: object, base: object = None) -> str:
    """The key of ``parent_key``'s specialization named ``label``: the existing definition with the same
    normal form (or the skill the label leads to, ``existing_skill``), or a new one with its names and aliases.
    ``base``: a new one's base in a TYPED_BASE family (ignored otherwise, and when it exists). Writes without
    committing: the caller is the service call that saves the use, and commits (or rolls back) both together.
    Two requests naming the same one at once get the same row."""
    key, text, exists = prepare(conn, parent_key, label)
    if exists:
        return key
    if parent_key in TYPED_BASE:
        if base is None or str(base).strip() == "":
            base = TYPED_BASE[parent_key]
        if base is None:
            raise ValidationError(Msg("spec_base_needed", skill=parent_key))
        base = clean_base(base)
    else:
        base = None
    parent = conn.execute("SELECT category_key, base, is_derived, derived_formula, ruleset FROM skill_defs "
                          "WHERE key = ?", (parent_key,)).fetchone()
    if parent is None:
        raise ValidationError(Msg("spec_not_family"))
    conn.execute("INSERT OR IGNORE INTO skill_defs (key, category_key, base, is_derived, derived_formula, "
                 "ruleset, parent_key, spec_label) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (key, parent["category_key"], parent["base"] if base is None else base, parent["is_derived"],
                  parent["derived_formula"],
                  parent["ruleset"], parent_key, text))
    skill_id = conn.execute("SELECT skill_id FROM skill_defs WHERE key = ?", (key,)).fetchone()[0]
    for lang, name in display_names(conn, parent_key, text).items():
        conn.execute("INSERT OR IGNORE INTO skill_def_i18n (skill_id, lang, name) VALUES (?, ?, ?)",
                     (skill_id, lang, name))
        for alias in dict.fromkeys((name, name.replace(" (", "(", 1))):
            conn.execute("INSERT OR IGNORE INTO skill_def_aliases (lang, alias, skill_id) VALUES (?, ?, ?)",
                         (lang, alias, skill_id))
    return key


def save_planned(conn, pending) -> None:
    """Finish naming new skills before handing off to the roll writer."""
    if pending:
        with one_tx(conn):
            ensure_all(conn, pending)


def ensure_all(conn: sqlite3.Connection, pending: Optional[Sequence[Tuple[str, str, str]]]) -> None:
    """``ensure`` each (key, family, label[, base]) a screen carried for a specialization named but not saved
    yet; the key it gets must be the one the screen showed."""
    for key, parent_key, label, *base in pending or ():
        if ensure(conn, parent_key, label, base[0] if base else None) != key:
            raise ValidationError(Msg("spec_not_family"))


def drop_unused(conn: sqlite3.Connection) -> int:
    """Remove every specialization definition (with its names and aliases) that nothing uses (module
    docstring). No commit: called by each writer that can remove a use, inside its transaction."""
    gone = [r[0] for r in conn.execute(f"SELECT skill_id FROM skill_defs WHERE parent_key IS NOT NULL "
                                       f"AND key NOT IN ({_USED})")]
    for skill_id in gone:
        conn.execute("DELETE FROM skill_def_aliases WHERE skill_id = ?", (skill_id,))
        conn.execute("DELETE FROM skill_def_i18n WHERE skill_id = ?", (skill_id,))
        conn.execute("DELETE FROM skill_defs WHERE skill_id = ?", (skill_id,))
    return len(gone)


# --- names typed by players: "Language (French)", "外语(French)" -------------------------------------

def split_name(text: object) -> Optional[Tuple[str, str]]:
    """(family part, label part) of "<family> (<label>)" (either bracket style, with or without the
    space); None when the text has no bracketed ending."""
    s = str(text or "").strip()
    if len(s) < 3 or s[-1] not in _CLOSE:
        return None
    i = max(s.rfind(o) for o in _OPEN)
    if i <= 0:
        return None
    return s[:i].strip(), s[i + 1:-1]


def parse_name(conn: sqlite3.Connection, text: object) -> Optional[Tuple[str, str]]:
    """(family, label) when ``text`` is a family's name in either language followed by a label in brackets."""
    parts = split_name(text)
    if parts is None or not normal_form(parts[1]):
        return None
    fam = normal_form(parts[0])
    for parent in FAMILIES:
        names = {family_name(parent)} | {r[0] for r in conn.execute(
            "SELECT i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id WHERE sd.key = ?",
            (parent,))}
        if fam in {normal_form(n) for n in names}:
            return parent, parts[1]
    return None


def lookup(conn: sqlite3.Connection, text: object) -> Optional[str]:
    """The key of an existing specialization written in any spelling with the same normal form as
    "<family> (<label>)" with either language's family name (or as one of its names); None otherwise."""
    parsed = parse_name(conn, text)
    if parsed is not None:
        key = key_for(*parsed)
        if conn.execute("SELECT 1 FROM skill_defs WHERE key = ?", (key,)).fetchone():
            return key
    nf = normal_form(text)
    if not nf:
        return None
    for key, name in conn.execute(
            "SELECT sd.key, i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id "
            "WHERE sd.parent_key IS NOT NULL UNION ALL SELECT sd.key, a.alias FROM skill_def_aliases a "
            "JOIN skill_defs sd ON sd.skill_id = a.skill_id WHERE sd.parent_key IS NOT NULL"):
        if normal_form(name) == nf:
            return key
    return None


# --- creation boxes that ask for one known family's label -------------------------------------------

def _headings(conn: sqlite3.Connection, family: str) -> List[str]:
    names = {family_name(family)}
    names.update(row[0] for row in conn.execute(
        "SELECT i.name FROM skill_def_i18n i JOIN skill_defs d USING(skill_id) WHERE d.key = ?", (family,)))
    return sorted(names, key=len, reverse=True)


def editable_label(conn: sqlite3.Connection, family: str, label: str, lang: str) -> str:
    """Show the entire name if the label itself starts with the family heading."""
    if any(label.casefold().startswith(h.casefold()) for h in _headings(conn, family)):
        return spec_name(conn, family, label, "en" if lang == "both" else lang)
    return label


def prepare_input(conn: sqlite3.Connection, family: str, text: object) -> Tuple[str, str, bool]:
    """Only a creation box with a known family may remove its own heading."""
    raw = str(text or "").strip(" \t")
    for heading in _headings(conn, family):
        if raw[:len(heading)].casefold() != heading.casefold():
            continue
        tail = raw[len(heading):]
        rest = tail.lstrip(" \t")
        if len(rest) >= 2 and rest[0] + rest[-1] in ("()", "（）", "[]", "［］", "【】"):
            inner = rest[1:-1]
        elif rest.startswith(":"):
            inner = rest[1:]
        elif tail.startswith(" - "):
            inner = tail[3:]
        else:
            continue
        # Punctuation folds out of keys. Check the stored spelling before
        # treating a dash or full-width brackets as part of the heading.
        row = conn.execute("SELECT spec_label FROM skill_defs WHERE key = ?",
                           (key_for(family, raw),)).fetchone()
        if row and row[0].casefold() == " ".join(raw.split()).casefold():
            return prepare(conn, family, raw)
        return prepare(conn, family, inner)
    return prepare(conn, family, raw)


def example(family: str) -> str:
    """A complete name for a correction."""
    samples = {"language_foreign": "French", "pilot": "Aircraft", "survival": "Desert",
               "lore": "Dream", "art_craft": "Photography", "science": "Chemistry",
               "fighting": "Brawl", "firearms": "Handgun", CUSTOM: "Etiquette"}
    return f"{family_name(family)} ({samples[family]})"


# --- lists --------------------------------------------------------------------------------------

def parent_of(conn: sqlite3.Connection, key: str) -> Optional[str]:
    """The stored parent of a specialization; None for any other skill."""
    row = conn.execute("SELECT parent_key FROM skill_defs WHERE key = ?", (key,)).fetchone()
    return row[0] if row is not None and row[0] else None


def children(conn: sqlite3.Connection, parent_key: str) -> List[Tuple[str, str]]:
    """(key, label) of every specialization of ``parent_key`` defined now, by label."""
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
                 limit: Optional[int] = 25) -> List[Tuple[str, Optional[str]]]:
    """What the naming screen offers for a family, at most ``limit``: the book's suggestions first (with
    the key when one is defined), then (label, key) for the other specializations defined now, the
    investigator's own first. No name twice."""
    mine = set(held(conn, investigator_id)) if investigator_id is not None else set()
    existing = children(conn, parent_key)
    by_key = dict(existing)
    out: List[Tuple[str, Optional[str]]] = []
    seen = set()
    for s in suggestions(parent_key):
        k = key_for(parent_key, s)
        if k not in seen:
            out.append((by_key.get(k) or s, k if k in by_key else None))
            seen.add(k)
    rest = [(label, key) for key, label in existing if key not in seen]
    rest.sort(key=lambda lk: lk[1] not in mine)
    return (out + rest)[:limit]


__all__ = ["BARE", "BASE_MAX", "CUSTOM", "FIXED_CATEGORY", "OWN_LANGUAGE", "TYPED_BASE", "clean_base",
           "existing_skill", "families_listed", "is_own_language_name", "own_language_label", "own_language_names",
           "slot_families",
           "CHILDREN_MAX", "FAMILIES", "KEY_MAX", "LABEL_MAX", "carried", "children", "clean_label", "display_names",
           "drop_unused", "ensure", "ensure_all", "family_name", "family_of", "held", "is_family", "key_for",
           "lookup", "needs_name", "prepare_input", "NAME_INPUT_MAX", "name_options", "names_for", "normal_form",
           "editable_label", "example", "parent_of", "parse_name", "prepare", "short_name", "slug",
           "spec_name", "split_name", "suggestions"]
