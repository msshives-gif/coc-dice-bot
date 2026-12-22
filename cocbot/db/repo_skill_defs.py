from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence

from engine.storage.connection import get_conn
from engine.text.i18n import fallback_name

SUPPORTED_LANGS: Sequence[str] = ("en", "zh")


@dataclass(frozen=True)
class SkillDef:
    skill_id: int
    key: str
    base: int
    category_key: str | None
    is_derived: int
    derived_formula: str | None
    display_name: str


def guess_lang(text: str) -> str:
    return "zh" if any("一" <= ch <= "鿿" for ch in text) else "en"


def _row_to_def(row: sqlite3.Row) -> SkillDef:
    return SkillDef(
        skill_id=int(row["skill_id"]),
        key=str(row["key"]),
        base=int(row["base"]),
        category_key=row["category_key"],
        is_derived=int(row["is_derived"]),
        derived_formula=row["derived_formula"],
        display_name=str(row["display_name"] or row["key"]),
    )


_SELECT = """
    SELECT sd.skill_id, sd.key, sd.base, sd.category_key, sd.is_derived, sd.derived_formula,
           i.name AS display_name
"""


def _resolve(conn: sqlite3.Connection, q: str, lang: str, display_lang: str) -> Optional[SkillDef]:
    # 1) alias (exact, then case-insensitive)
    for cmp in ("a.alias = ?", "lower(a.alias) = lower(?)"):
        row = conn.execute(
            _SELECT
            + f"""
            FROM skill_def_aliases a
            JOIN skill_defs sd ON sd.skill_id = a.skill_id
            LEFT JOIN skill_def_i18n i ON i.skill_id = sd.skill_id AND i.lang = ?
            WHERE a.lang = ? AND {cmp}
            """,
            (display_lang, lang, q),
        ).fetchone()
        if row is not None:
            return _row_to_def(row)

    # 2) localized display name (case-insensitive)
    row = conn.execute(
        _SELECT
        + """
        FROM skill_def_i18n n
        JOIN skill_defs sd ON sd.skill_id = n.skill_id
        LEFT JOIN skill_def_i18n i ON i.skill_id = sd.skill_id AND i.lang = ?
        WHERE n.lang = ? AND lower(n.name) = lower(?)
        """,
        (display_lang, lang, q),
    ).fetchone()
    return _row_to_def(row) if row is not None else None


# A skill as the books print it under its group, e.g. "Firearms (Handgun)" or "Fighting (Brawl)": the group name ->
# the category its skills are stored under (the skills themselves are stored by their own names).
_GROUPS = {"fighting": "combat", "格斗": "combat", "firearms": "shooting", "射击": "shooting",
           "science": "science", "科学": "science", "art/craft": "craft", "art and craft": "craft", "技艺": "craft"}


def _in_group(conn: sqlite3.Connection, q: str, lang: str) -> Optional[SkillDef]:
    from cocbot.specializations import split_name
    parts = split_name(q)
    category = _GROUPS.get(re.sub(r"\s+", " ", parts[0].lower())) if parts else None
    if category is None or not parts[1].strip():
        return None
    found = resolve_skill(parts[1].strip(), lang=lang, conn=conn)
    return found if found is not None and found.category_key == category else None


def resolve_skill(
    query: str,
    lang: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> Optional[SkillDef]:
    """
    Resolve user input -> skill definition.

    Order: aliases, then localized names (the guessed language first, then the
    other supported languages), then the canonical key (``spot_hidden`` /
    ``spot hidden``). Matching is case-insensitive. The display name is
    returned in the language the user typed.
    """
    q = (query or "").strip()
    if not q:
        return None
    primary = lang or guess_lang(q)
    langs: List[str] = [primary] + [l for l in SUPPORTED_LANGS if l != primary]

    def run(c: sqlite3.Connection) -> Optional[SkillDef]:
        for l in langs:
            found = _resolve(c, q, l, primary)
            if found:
                return found
        key = re.sub(r"[\s\-/]+", "_", q.lower())
        row = c.execute(
            _SELECT
            + """
            FROM skill_defs sd
            LEFT JOIN skill_def_i18n i ON i.skill_id = sd.skill_id AND i.lang = ?
            WHERE sd.key = ?
            """,
            (primary, key),
        ).fetchone()
        if row is None:
            # a specialization in any spelling with the same normal form (docs/PULP.md "Specializations")
            from cocbot.specializations import lookup
            found = lookup(c, q)
            if found is not None:
                row = c.execute(_SELECT + " FROM skill_defs sd LEFT JOIN skill_def_i18n i ON "
                                "i.skill_id = sd.skill_id AND i.lang = ? WHERE sd.key = ?", (primary, found)).fetchone()
        if row is None:
            return _in_group(c, q, primary) or _by_normal_form(c, q, primary)
        return _row_to_def(row) if row is not None else None

    if conn is not None:
        return run(conn)
    with get_conn() as c:
        return run(c)


def _by_normal_form(c: sqlite3.Connection, q: str, primary: str) -> Optional[SkillDef]:
    """A name or alias written with other spacing or punctuation ("Language (Own)" for "Language(Own)"):
    the one skill whose name has the same normal form (cocbot.specializations.normal_form); None when none or
    several do."""
    from cocbot.specializations import normal_form
    want = normal_form(q)
    if not want:
        return None
    keys = {key for key, name in c.execute(
        "SELECT sd.key, i.name FROM skill_defs sd JOIN skill_def_i18n i ON i.skill_id = sd.skill_id "
        "UNION ALL SELECT sd.key, a.alias FROM skill_defs sd JOIN skill_def_aliases a ON a.skill_id = sd.skill_id")
        if normal_form(name) == want}
    if len(keys) != 1:
        return None
    row = c.execute(_SELECT + " FROM skill_defs sd LEFT JOIN skill_def_i18n i ON i.skill_id = sd.skill_id AND "
                    "i.lang = ? WHERE sd.key = ?", (primary, keys.pop())).fetchone()
    return _row_to_def(row) if row is not None else None


def skill_display_names(conn: sqlite3.Connection, keys: Iterable[str], lang: str = "en") -> dict:
    keys = list(keys)
    if not keys:
        return {}
    marks = ",".join("?" for _ in keys)
    rows = conn.execute(
        f"""
        SELECT sd.key, COALESCE(i.name, sd.key) AS name
        FROM skill_defs sd
        LEFT JOIN skill_def_i18n i ON i.skill_id = sd.skill_id AND i.lang = ?
        WHERE sd.key IN ({marks})
        """,
        (lang, *keys),
    ).fetchall()
    return {r["key"]: r["name"] for r in rows}


def search_skills(conn: sqlite3.Connection, prefix: str, limit: int = 25, lang: str = "both",
                  only: Optional[Iterable[str]] = None) -> List[tuple]:
    """(key, display) pairs for autocomplete. The search covers every language; the display follows
    ``lang``: English, Chinese (English where there is no Chinese name), or both. ``only``: the keys the
    caller can use; the others are left out before ``limit`` is applied, so they never take its places."""
    allowed = None if only is None else set(only)
    p = (prefix or "").strip().lower()
    rows = conn.execute(
        """
        SELECT sd.key AS key,
               MAX(CASE WHEN i.lang='en' THEN i.name END) AS en,
               MAX(CASE WHEN i.lang='zh' THEN i.name END) AS zh
        FROM skill_defs sd
        LEFT JOIN skill_def_i18n i ON i.skill_id = sd.skill_id
        GROUP BY sd.key
        HAVING ? = '' OR lower(sd.key) LIKE '%' || ? || '%'
            OR lower(COALESCE(en,'')) LIKE '%' || ? || '%'
            OR COALESCE(zh,'') LIKE '%' || ? || '%'
        ORDER BY COALESCE(en, sd.key)
        LIMIT ?
        """,
        (p, p.replace(" ", "_"), p, p, -1 if allowed is not None else limit),
    ).fetchall()
    out = []
    for r in rows:
        if allowed is not None and r["key"] not in allowed:
            continue
        if len(out) >= limit:
            break
        label = r["en"] or r["key"]
        if r["zh"] and lang == "zh":
            label = r["zh"]
        elif r["zh"] and lang != "en":
            label = f"{label} / {r['zh']}"
        out.append((r["key"], label))
    return out


def skill_names_by_lang(conn: sqlite3.Connection) -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {"en": {}, "zh": {}}
    for key, lang, name in conn.execute(
        "SELECT sd.key, i.lang, i.name FROM skill_defs sd JOIN skill_def_i18n i ON i.skill_id = sd.skill_id "
        "WHERE i.lang IN ('en', 'zh')"
    ):
        out[lang][key] = name
    return out


def skill_names(conn: sqlite3.Connection, lang: str) -> Dict[str, str]:
    """Display name per skill key in ``lang``; bilingual is 'English · 中文'."""
    by = skill_names_by_lang(conn)
    keys = [r[0] for r in conn.execute("SELECT key FROM skill_defs")]
    out = {}
    for k in keys:
        en = by["en"].get(k) or fallback_name(k)
        zh = by["zh"].get(k) or en
        out[k] = zh if lang == "zh" else (f"{en} · {zh}" if lang == "both" and zh != en else en)
    return out
