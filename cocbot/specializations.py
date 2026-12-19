"""Skill specializations: Language (French), Pilot (Aircraft), Survival (Arctic), Lore (Dream).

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
equal; the key is derived from the normal form alone (``key_for``).

The family's own skill (``language_foreign``, ``pilot``, ``survival``, ``lore``) stays in the catalogue
as the "name one" entry: no writer raises it above its base, and a fixed occupation slot naming it is a
choice the hero has to make.
"""
from __future__ import annotations

import functools
import hashlib
import sqlite3
import unicodedata
from typing import Dict, List, Optional, Sequence, Tuple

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
KEY_MAX = 64
CHILDREN_MAX = 200                     # per family, counting definitions in use
SEP = "__"
_REFUSED = set("*_~|`>#@:") | set("()[]{}<>（）【】「」『』〔〕《》〈〉")
_OPEN, _CLOSE = "(（", ")）"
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
    en = f"{family_name(parent_key)} ({label})"
    zh_parent = conn.execute("SELECT i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id "
                             "WHERE sd.key = ? AND i.lang = 'zh'", (parent_key,)).fetchone()
    zh = f"{zh_parent[0] if zh_parent else family_name(parent_key)} ({label})"
    return zh if lang == "zh" else (f"{en} · {zh}" if lang == "both" and zh != en else en)


def display_names(conn: sqlite3.Connection, parent_key: str, label: str) -> Dict[str, str]:
    """{"en": ..., "zh": ...} from ``spec_name``: the names ``ensure`` writes, and the names shown for one
    not saved yet."""
    return {lang: spec_name(conn, parent_key, label, lang) for lang in ("en", "zh")}


def carried(conn: sqlite3.Connection, keys: Sequence[str]) -> List[Tuple[str, str, str]]:
    """(key, family, stored label) of each defined specialization among ``keys``: what a screen carries so
    that a save after the definition went (its last use removed) makes it again (``ensure_all``), and so
    that its name can still be shown."""
    out = []
    for key in dict.fromkeys(k for k in keys if family_of(k)):
        row = conn.execute("SELECT parent_key, spec_label FROM skill_defs WHERE key = ? AND parent_key IS NOT NULL",
                           (key,)).fetchone()
        if row is not None:
            out.append((key, row[0], row[1]))
    return out


def names_for(conn: sqlite3.Connection, keys: Sequence[str], lang: str,
              pending: Sequence[Tuple[str, str, str]] = ()) -> Dict[str, str]:
    """``spec_name`` in ``lang`` for each specialization among ``keys`` that is defined, or carried in
    ``pending`` as (key, family, label)."""
    have = {p[0]: p for p in carried(conn, keys)}
    for p in pending:
        have.setdefault(p[0], tuple(p))
    return {k: spec_name(conn, p[1], p[2], lang) for k, p in have.items() if k in keys}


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
    _refuse_taken(conn, parent_key, key, text)
    live = conn.execute(f"SELECT COUNT(*) FROM skill_defs WHERE parent_key = ? AND key IN ({_USED})",
                        (parent_key,)).fetchone()[0]
    if live >= CHILDREN_MAX:
        raise ValidationError(Msg("spec_too_many", n=CHILDREN_MAX, skill=parent_key))
    return key, text, False


def _refuse_taken(conn: sqlite3.Connection, parent_key: str, key: str, text: str) -> None:
    """Refuse a label whose names would identify another skill: its normal form equals that of the label
    part of another skill's name or alias in this family ("Language(Own)": Own, Ówn, Own.), or a name or
    alias it would create (either language, with or without the space) has the normal form of another
    skill's name, alias or key. Compared in Python with ``normal_form``, never with SQL lower()."""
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


def ensure(conn: sqlite3.Connection, parent_key: str, label: object) -> str:
    """The key of ``parent_key``'s specialization named ``label``: the existing definition with the same
    normal form, or a new one with its names and aliases. Writes without committing: the caller is the
    service call that saves the use, and commits (or rolls back) both together. Two requests naming the
    same one at once get the same row."""
    key, text, exists = prepare(conn, parent_key, label)
    if exists:
        return key
    parent = conn.execute("SELECT category_key, base, is_derived, derived_formula, ruleset FROM skill_defs "
                          "WHERE key = ?", (parent_key,)).fetchone()
    if parent is None:
        raise ValidationError(Msg("spec_not_family"))
    conn.execute("INSERT OR IGNORE INTO skill_defs (key, category_key, base, is_derived, derived_formula, "
                 "ruleset, parent_key, spec_label) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (key, parent["category_key"], parent["base"], parent["is_derived"], parent["derived_formula"],
                  parent["ruleset"], parent_key, text))
    skill_id = conn.execute("SELECT skill_id FROM skill_defs WHERE key = ?", (key,)).fetchone()[0]
    for lang, name in display_names(conn, parent_key, text).items():
        conn.execute("INSERT OR IGNORE INTO skill_def_i18n (skill_id, lang, name) VALUES (?, ?, ?)",
                     (skill_id, lang, name))
        for alias in dict.fromkeys((name, name.replace(" (", "(", 1))):
            conn.execute("INSERT OR IGNORE INTO skill_def_aliases (lang, alias, skill_id) VALUES (?, ?, ?)",
                         (lang, alias, skill_id))
    return key


def ensure_all(conn: sqlite3.Connection, pending: Optional[Sequence[Tuple[str, str, str]]]) -> None:
    """``ensure`` each (key, family, label) a screen carried for a specialization named but not saved yet;
    the key it gets must be the one the screen showed."""
    for key, parent_key, label in pending or ():
        if ensure(conn, parent_key, label) != key:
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
                 limit: int = 25) -> List[Tuple[str, Optional[str]]]:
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


__all__ = ["CHILDREN_MAX", "FAMILIES", "KEY_MAX", "LABEL_MAX", "carried", "children", "clean_label", "display_names",
           "drop_unused", "ensure", "ensure_all", "family_name", "family_of", "held", "is_family", "key_for",
           "lookup", "name_options", "names_for", "normal_form", "parent_of", "parse_name", "prepare", "short_name", "slug",
           "spec_name", "split_name", "suggestions"]
