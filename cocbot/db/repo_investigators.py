"""SQL access for investigators. No permission logic lives here.

Callers outside ``cocbot.characters.service`` should not use this module
directly: the service is what enforces ownership.
"""
from __future__ import annotations

import sqlite3
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

from cocbot.db.sheet_outbox import copying
from cocbot.characters.models import CHAR_COLUMNS, HeldTalent, Investigator

NOW = "strftime('%Y-%m-%dT%H:%M:%fZ','now')"

_UPDATABLE = {
    "name", "status", "occupation", "age", "pronouns", "residence", "birthplace",
    "luck", "hp_current", "mp_current", "san_current", "creation_step", "notes", "archived_at",
    "status_before_archive", "occupation_id", "creation_validated", "skill_point_stat",
    "ruleset", "archetype_key", "core_characteristic", "low_pulp_hp", "creation_talents",
    "core_pending", "char_rolls", "creation_notes", "creation_campaign_id", "own_language", *CHAR_COLUMNS.values(),
    "backstory", "my_story", "gear", "portrait_url", "cash", "assets",          # migration 112 (lane B1)
    "experience_package", "experience_json", "experience_san",                 # migration 115 (lane X)
    "believer",
    "luck_starting",                                                           # migration 119 (lane P2)
    "san_starting",                                                            # migration 127 (sweep K)
    "key_connection",                                                          # migration 126 (sweep P)
    "age_band",                                                                # migration 120 (lane AG)
    "armour",                                                                  # migration 121 (lane CB)
    "imported_sheet",                                                          # migration 133 (batch 16, lane I)
    "quick_skills",                                                            # migration 134 (fix run FX15X)
}


def _row_to_investigator(row: sqlite3.Row, skills: Mapping[str, int],
                         talents: Iterable[str] = ()) -> Investigator:
    return Investigator(
        id=int(row["investigator_id"]),
        owner_user_id=str(row["owner_user_id"]),
        name=row["name"],
        status=row["status"],
        occupation=row["occupation"],
        age=row["age"],
        pronouns=row["pronouns"],
        residence=row["residence"],
        birthplace=row["birthplace"],
        characteristics={k: row[col] for k, col in CHAR_COLUMNS.items()},
        luck=row["luck"],
        hp_current=row["hp_current"],
        mp_current=row["mp_current"],
        san_current=row["san_current"],
        creation_step=row["creation_step"],
        notes=row["notes"],
        status_before_archive=row["status_before_archive"],
        occupation_id=row["occupation_id"],
        creation_validated=bool(row["creation_validated"]),
        skill_point_stat=row["skill_point_stat"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        skills=dict(skills),
        ruleset=row["ruleset"],
        archetype_key=row["archetype_key"],
        core_characteristic=row["core_characteristic"],
        low_pulp_hp=bool(row["low_pulp_hp"]),
        creation_talents=int(row["creation_talents"]),
        core_pending=bool(row["core_pending"]),
        char_rolls=row["char_rolls"] if "char_rolls" in row.keys() else None,
        creation_notes=row["creation_notes"] if "creation_notes" in row.keys() else None,
        talents=tuple(talents),
        rev=int(row["rev"]) if "rev" in row.keys() else 0,
        creation_campaign_id=row["creation_campaign_id"] if "creation_campaign_id" in row.keys() else None,
        own_language=row["own_language"] if "own_language" in row.keys() else None,
        experience_package=row["experience_package"] if "experience_package" in row.keys() else None,
        believer=bool(row["believer"]) if "believer" in row.keys() else True,
        experience_san=int(row["experience_san"] or 0) if "experience_san" in row.keys() else 0,
        luck_starting=row["luck_starting"] if "luck_starting" in row.keys() else None,
        san_starting=row["san_starting"] if "san_starting" in row.keys() else None,
        age_band=row["age_band"] if "age_band" in row.keys() else None,
        imported_sheet=row["imported_sheet"] if "imported_sheet" in row.keys() else None,
        quick_skills=(None if "quick_skills" not in row.keys() or row["quick_skills"] is None
                      else bool(row["quick_skills"])),
    )


def load_skills(conn: sqlite3.Connection, investigator_id: int) -> Dict[str, int]:
    rows = conn.execute(
        "SELECT skill_key, value FROM investigator_skills WHERE investigator_id=? AND specialization=''",
        (investigator_id,),
    ).fetchall()
    return {r["skill_key"]: int(r["value"]) for r in rows}


def load_talents(conn: sqlite3.Connection, investigator_id: int) -> List[Tuple[str, str, str, Optional[str]]]:
    """(talent_key, kind, source, note) for every talent, in the order they were added."""
    rows = conn.execute(
        "SELECT talent_key, kind, source, note FROM investigator_talents WHERE investigator_id=? ORDER BY rowid",
        (int(investigator_id),),
    ).fetchall()
    return [(r[0], r[1], r[2], r[3]) for r in rows]


def _talent_keys(conn: sqlite3.Connection, investigator_id: int) -> List[str]:
    """The keys, each carrying its choice (lane Hc: HeldTalent; a note naming a skill is shown by its English name)."""
    rows = conn.execute(
        "SELECT t.talent_key, t.note, (SELECT i.name FROM skill_defs sd JOIN skill_def_i18n i ON i.skill_id = sd.skill_id "
        "AND i.lang = 'en' WHERE sd.key = t.note) FROM investigator_talents t WHERE t.investigator_id=? ORDER BY t.rowid",
        (int(investigator_id),)).fetchall()
    return [HeldTalent(r[0], r[1], r[2]) for r in rows]


def set_talent_note(conn: sqlite3.Connection, investigator_id: int, talent_key: str, note: Optional[str]) -> None:
    """Lane Hc: the choice a held talent was taken with. No commit."""
    conn.execute("UPDATE investigator_talents SET note=? WHERE investigator_id=? AND talent_key=?",
                 (note, int(investigator_id), talent_key))
    conn.execute(f"UPDATE investigators SET updated_at={NOW} WHERE investigator_id=?", (int(investigator_id),))


def add_talent(conn: sqlite3.Connection, investigator_id: int, talent_key: str, kind: str,
               source: str = "creation", note: Optional[str] = None) -> None:
    """Record a talent. A duplicate key raises sqlite3.IntegrityError. No commit."""
    conn.execute(
        "INSERT INTO investigator_talents (investigator_id, talent_key, kind, source, note) VALUES (?, ?, ?, ?, ?)",
        (int(investigator_id), talent_key, kind, source, note),
    )
    conn.execute(f"UPDATE investigators SET updated_at={NOW} WHERE investigator_id=?", (int(investigator_id),))


def remove_talent(conn: sqlite3.Connection, investigator_id: int, talent_key: str) -> None:
    conn.execute("DELETE FROM investigator_talents WHERE investigator_id=? AND talent_key=?",
                 (int(investigator_id), talent_key))
    conn.execute(f"UPDATE investigators SET updated_at={NOW} WHERE investigator_id=?", (int(investigator_id),))


def get(conn: sqlite3.Connection, investigator_id: int) -> Optional[Investigator]:
    row = conn.execute("SELECT * FROM investigators WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    if row is None:
        return None
    return _row_to_investigator(row, load_skills(conn, int(investigator_id)),
                                _talent_keys(conn, int(investigator_id)))


def list_for_owner(conn: sqlite3.Connection, owner_user_id: str, include_archived: bool = False) -> List[Investigator]:
    sql = "SELECT * FROM investigators WHERE owner_user_id=?"
    if not include_archived:
        sql += " AND status<>'archived'"
    sql += " ORDER BY status='archived', lower(name), investigator_id"
    rows = conn.execute(sql, (str(owner_user_id),)).fetchall()
    return [_row_to_investigator(r, load_skills(conn, int(r["investigator_id"])),
                                 _talent_keys(conn, int(r["investigator_id"]))) for r in rows]


def count_live(conn: sqlite3.Connection, owner_user_id: str) -> int:
    return int(conn.execute(
        "SELECT COUNT(*) FROM investigators WHERE owner_user_id=? AND status<>'archived'",
        (str(owner_user_id),),
    ).fetchone()[0])


def name_taken(conn: sqlite3.Connection, owner_user_id: str, name: str, exclude_id: Optional[int] = None) -> bool:
    row = conn.execute(
        """
        SELECT 1 FROM investigators
        WHERE owner_user_id=? AND name=? COLLATE NOCASE AND status<>'archived'
          AND (? IS NULL OR investigator_id<>?)
        """,
        (str(owner_user_id), name, exclude_id, exclude_id),
    ).fetchone()
    return row is not None


def insert(conn: sqlite3.Connection, owner_user_id: str, fields: Mapping[str, object]) -> int:
    cols = ["owner_user_id"] + list(fields)
    for c in fields:
        if c not in _UPDATABLE:
            raise KeyError(c)
    marks = ",".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO investigators ({','.join(cols)}) VALUES ({marks})",
        (str(owner_user_id), *fields.values()),
    )
    return int(cur.lastrowid)


# Everything an investigator's sheet is made of besides its own row (lane Un-b: copies). Not the campaign
# tables, the active selections or the play history: a copy is in no campaign and has no history.
SHEET_TABLES = ("investigator_skills", "investigator_occupation_picks", "investigator_skill_points",
                "investigator_talents", "investigator_weapons", "investigator_quick_values")   # fx16d
# Columns of the investigators row a copy does not take from its source.
_NOT_COPIED = {"investigator_id", "owner_user_id", "name", "status", "status_before_archive", "archived_at",
               "created_at", "updated_at", "rev"}


def _columns(conn: sqlite3.Connection, table: str) -> List[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


@copying()
def copy_investigator(conn: sqlite3.Connection, source_id: int, fields: Mapping[str, object]) -> int:
    """A new investigator with every column and every sheet row of ``source_id`` (talents in their order),
    and ``fields`` (name, status, ...) in place of the source's. Every column is read from the table, so a
    later migration's column is copied too. No commit."""
    for c in fields:
        if c not in _UPDATABLE:
            raise KeyError(c)
    owner = conn.execute("SELECT owner_user_id FROM investigators WHERE investigator_id=?",
                         (int(source_id),)).fetchone()[0]
    taken = [c for c in _columns(conn, "investigators") if c not in _NOT_COPIED and c not in fields]
    chosen = ["?" for _ in fields]
    cur = conn.execute(
        f"INSERT INTO investigators ({','.join(['owner_user_id', *fields, *taken])}) "
        f"SELECT {','.join(['?', *chosen, *taken])} FROM investigators WHERE investigator_id=?",
        (owner, *fields.values(), int(source_id)))
    new_id = int(cur.lastrowid)
    for table in SHEET_TABLES:
        rest = [c for c in _columns(conn, table) if c not in ("investigator_id", "weapon_id")]  # a weapon: new id
        conn.execute(f"INSERT INTO {table} (investigator_id, {','.join(rest)}) SELECT ?, {','.join(rest)} "
                     f"FROM {table} WHERE investigator_id=? ORDER BY rowid", (new_id, int(source_id)))
    return new_id


def update(conn: sqlite3.Connection, investigator_id: int, fields: Mapping[str, object]) -> None:
    if not fields:
        return
    for c in fields:
        if c not in _UPDATABLE:
            raise KeyError(c)
    assignments = ", ".join(f"{c}=?" for c in fields)
    conn.execute(
        f"UPDATE investigators SET {assignments}, updated_at={NOW} WHERE investigator_id=?",
        (*fields.values(), int(investigator_id)),
    )


def delete(conn: sqlite3.Connection, investigator_id: int) -> None:
    conn.execute("DELETE FROM investigators WHERE investigator_id=?", (int(investigator_id),))


def set_skill(conn: sqlite3.Connection, investigator_id: int, skill_key: str, value: int,
              source: Optional[str] = None) -> None:
    """Write one skill value. ``source`` ('manual' or 'allocation') also replaces the row's source;
    None keeps an existing row's source (a new row gets the column default, 'manual')."""
    if source is None:
        conn.execute(
            f"""
            INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value)
            VALUES (?, ?, '', ?)
            ON CONFLICT(investigator_id, skill_key, specialization)
            DO UPDATE SET value=excluded.value, updated_at={NOW}
            """,
            (int(investigator_id), skill_key, int(value)),
        )
    else:
        conn.execute(
            f"""
            INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, source)
            VALUES (?, ?, '', ?, ?)
            ON CONFLICT(investigator_id, skill_key, specialization)
            DO UPDATE SET value=excluded.value, source=excluded.source, updated_at={NOW}
            """,
            (int(investigator_id), skill_key, int(value), source),
        )
    conn.execute(f"UPDATE investigators SET updated_at={NOW} WHERE investigator_id=?", (int(investigator_id),))


def remove_skill(conn: sqlite3.Connection, investigator_id: int, skill_key: str) -> None:
    conn.execute(
        "DELETE FROM investigator_skills WHERE investigator_id=? AND skill_key=? AND specialization=''",
        (int(investigator_id), skill_key),
    )
    conn.execute(f"UPDATE investigators SET updated_at={NOW} WHERE investigator_id=?", (int(investigator_id),))


# --- active selection -----------------------------------------------------

def set_active(conn: sqlite3.Connection, user_id: str, scope: str, investigator_id: int) -> None:
    conn.execute(
        f"""
        INSERT INTO active_investigators (user_id, scope, investigator_id) VALUES (?, ?, ?)
        ON CONFLICT(user_id, scope) DO UPDATE SET investigator_id=excluded.investigator_id, updated_at={NOW}
        """,
        (str(user_id), scope, int(investigator_id)),
    )


def clear_active(conn: sqlite3.Connection, user_id: str, scope: str) -> None:
    conn.execute("DELETE FROM active_investigators WHERE user_id=? AND scope=?", (str(user_id), scope))


def active_ids(conn: sqlite3.Connection, user_id: str, scopes: Iterable[str]) -> Dict[str, int]:
    scopes = list(scopes)
    marks = ",".join("?" for _ in scopes)
    rows = conn.execute(
        f"SELECT scope, investigator_id FROM active_investigators WHERE user_id=? AND scope IN ({marks})",
        (str(user_id), *scopes),
    ).fetchall()
    return {r["scope"]: int(r["investigator_id"]) for r in rows}


def active_scopes_for(conn: sqlite3.Connection, user_id: str, investigator_id: int) -> List[str]:
    rows = conn.execute(
        "SELECT scope FROM active_investigators WHERE user_id=? AND investigator_id=? ORDER BY scope",
        (str(user_id), int(investigator_id)),
    ).fetchall()
    return [r["scope"] for r in rows]
