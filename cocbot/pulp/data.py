"""Pulp Cthulhu book data: archetypes, talents, roll tables and the occupation file.

Pure module: reads the JSON files under ``data/pulp/`` and resolves skill keys against
``skill_defs``. No Discord, no database writes. The files hold names, numbers and
own-words summaries only (see docs/PULP.md).
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

from cocbot.config import repo_root

CHARACTERISTICS = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")
GROUP_TOKENS: Dict[str, str] = {
    "@combat": "combat",
    "@shooting": "shooting",
    "@craft": "craft",
    "@science": "science",
    "@psychic": "psychic",
}
EFFECT_KEYS = ("healing_per_day", "luck_recovery_bonus", "starting_skill", "unlocks", "sanity_luck")
SLOT_KINDS = ("fixed", "choose", "any")


def data_dir() -> Path:
    return repo_root() / "data" / "pulp"


def occupations_path() -> Path:
    """The Pulp occupation catalogue (same schema as data/occupations/occupations.json)."""
    return data_dir() / "occupations.json"


@dataclass(frozen=True)
class Archetype:
    key: str
    name: str
    page: int
    core: Tuple[str, ...]
    bonus_points: int
    skills: Tuple[str, ...]
    skills_as_printed: Tuple[str, ...]
    talent_count: int
    required_talents: Tuple[str, ...]
    recommended_talents: Tuple[str, ...]
    suggested_occupations: Tuple[str, ...]
    special: Optional[str]
    issues: Tuple[str, ...]


@dataclass(frozen=True)
class Talent:
    key: str
    name: str
    table: str
    roll: int
    page: int
    summary: str
    bonus_die: Tuple[str, ...]
    reminder: Tuple[str, ...]
    luck_cost: Union[None, int, str]
    effects: Dict[str, Any] = field(compare=False, hash=False)
    issues: Tuple[str, ...] = ()


@dataclass(frozen=True)
class TableEntry:
    low: int
    high: int
    name: str
    summary: str


@dataclass(frozen=True)
class RollTable:
    key: str
    name: str
    page: int
    die: str
    entries: Tuple[TableEntry, ...]


@lru_cache(maxsize=None)
def _raw(name: str) -> dict:
    data = json.loads((data_dir() / name).read_text(encoding="utf-8"))
    if data.get("schema") != 1:
        raise ValueError(f"{name}: unsupported schema {data.get('schema')}")
    return data


@lru_cache(maxsize=None)
def _archetypes() -> Tuple[Archetype, ...]:
    out = []
    for a in _raw("archetypes.json")["archetypes"]:
        t = a["talents"]
        out.append(Archetype(
            key=a["key"], name=a["name"], page=int(a["page"]), core=tuple(a["core"]),
            bonus_points=int(a["bonus_points"]), skills=tuple(a["skills"]),
            skills_as_printed=tuple(a["skills_as_printed"]), talent_count=int(t["count"]),
            required_talents=tuple(t["required"]), recommended_talents=tuple(t["recommended"]),
            suggested_occupations=tuple(a["suggested_occupations"]), special=a.get("special"),
            issues=tuple(a.get("issues", [])),
        ))
    return tuple(out)


@lru_cache(maxsize=None)
def _talents() -> Tuple[Talent, ...]:
    return tuple(
        Talent(
            key=t["key"], name=t["name"], table=t["table"], roll=int(t["roll"]), page=int(t["page"]),
            summary=t["summary"], bonus_die=tuple(t["bonus_die"]), reminder=tuple(t["reminder"]),
            luck_cost=t["luck_cost"], effects=dict(t.get("effects", {})), issues=tuple(t.get("issues", [])),
        )
        for t in _raw("talents.json")["talents"]
    )


@lru_cache(maxsize=None)
def _tables() -> Tuple[RollTable, ...]:
    out = []
    for key, t in _raw("tables.json")["tables"].items():
        entries = tuple(TableEntry(int(e["roll"][0]), int(e["roll"][1]), e["name"], e["summary"]) for e in t["entries"])
        out.append(RollTable(key=key, name=t["name"], page=int(t["page"]), die=t["die"], entries=entries))
    return tuple(out)


def archetypes() -> Dict[str, Archetype]:
    return {a.key: a for a in _archetypes()}


def talents() -> Dict[str, Talent]:
    return {t.key: t for t in _talents()}


def tables() -> Dict[str, RollTable]:
    return {t.key: t for t in _tables()}


def archetype(key: str) -> Optional[Archetype]:
    return archetypes().get(key)


def talent(key: str) -> Optional[Talent]:
    return talents().get(key)


def _skill_rows(conn: sqlite3.Connection) -> List[Tuple[str, str]]:
    return [(r[0], r[1]) for r in conn.execute("SELECT key, category_key FROM skill_defs ORDER BY key")]


def expand_skills(tokens: Iterable[str], conn: sqlite3.Connection) -> List[str]:
    """Skill keys for a list of keys and group tokens (``@combat`` = every combat skill).

    Order is kept, duplicates dropped. A plain key is passed through unchecked; an
    unknown group token raises ValueError.
    """
    rows = _skill_rows(conn)
    out: List[str] = []
    for tok in tokens:
        if tok.startswith("@"):
            if tok not in GROUP_TOKENS:
                raise ValueError(f"unknown skill group {tok}")
            keys = [k for k, cat in rows if cat == GROUP_TOKENS[tok]]
        else:
            keys = [tok]
        for k in keys:
            if k not in out:
                out.append(k)
    return out


def _tiles(ranges: Iterable[Tuple[int, int]], n: int) -> bool:
    expected = 1
    for lo, hi in sorted(ranges):
        if lo != expected or hi < lo:
            return False
        expected = hi + 1
    return expected == n + 1


def _die_size(die: str) -> Optional[int]:
    m = re.fullmatch(r"1D(\d+)", die or "")
    return int(m.group(1)) if m else None


def _dupes(keys: List[str]) -> List[str]:
    seen, out = set(), []
    for k in keys:
        if k in seen and k not in out:
            out.append(k)
        seen.add(k)
    return out


def validate(conn: sqlite3.Connection) -> List[str]:
    """Problems in the Pulp data files, checked against this database's skill_defs.

    Unknown skills are reported as ``<where>: unknown skill '<key>'`` (group tokens
    with no skills in their category the same way), so callers can filter by key.
    """
    rows = _skill_rows(conn)
    known = {k for k, _ in rows}
    categories = {c for _, c in rows}
    problems: List[str] = []

    def check_skill(where: str, tok: str, allow_stats: bool = False) -> None:
        if tok.startswith("@"):
            if tok not in GROUP_TOKENS or GROUP_TOKENS[tok] not in categories:
                problems.append(f"{where}: unknown skill '{tok}'")
        elif tok not in known and not (allow_stats and tok in CHARACTERISTICS):
            problems.append(f"{where}: unknown skill '{tok}'")

    arch = _raw("archetypes.json")["archetypes"]
    tal = _raw("talents.json")["talents"]
    talent_keys = {t["key"] for t in tal}
    for k in _dupes([a["key"] for a in arch]):
        problems.append(f"archetypes: duplicate key '{k}'")
    for a in arch:
        where = f"archetype {a['key']}"
        for tok in a["skills"]:
            check_skill(where, tok)
        for c in a["core"]:
            if c not in CHARACTERISTICS:
                problems.append(f"{where}: bad core characteristic '{c}'")
        for t in a["talents"]["required"] + a["talents"]["recommended"]:
            if t not in talent_keys:
                problems.append(f"{where}: unknown talent '{t}'")

    for k in _dupes([t["key"] for t in tal]):
        problems.append(f"talents: duplicate key '{k}'")
    by_table: Dict[str, List[int]] = {}
    for t in tal:
        where = f"talent {t['key']}"
        by_table.setdefault(t["table"], []).append(int(t["roll"]))
        for s in list(t["bonus_die"]) + list(t["reminder"]):
            check_skill(where, s, allow_stats=True)
        eff = t.get("effects", {})
        for ek in eff:
            if ek not in EFFECT_KEYS:
                problems.append(f"{where}: unknown effect '{ek}'")
        for tok in eff.get("unlocks", []):
            check_skill(where, tok)
        if "starting_skill" in eff:
            check_skill(where, eff["starting_skill"]["skill"])
    for name, rolls in by_table.items():
        if not _tiles(((r, r) for r in rolls), 10):
            problems.append(f"talent table {name}: rolls do not tile 1-10")

    for key, t in _raw("tables.json")["tables"].items():
        n = _die_size(t["die"])
        if n is None:
            problems.append(f"table {key}: bad die '{t['die']}'")
        elif not _tiles(((int(e["roll"][0]), int(e["roll"][1])) for e in t["entries"]), n):
            problems.append(f"table {key}: rolls do not tile 1-{n}")

    occ = json.loads(occupations_path().read_text(encoding="utf-8"))["occupations"]
    for k in _dupes([o["key"] for o in occ]):
        problems.append(f"occupations: duplicate key '{k}'")
    for o in occ:
        where = f"occupation {o['key']}"
        for slot in o["slots"]:
            if slot["kind"] not in SLOT_KINDS:
                problems.append(f"{where}: bad slot kind '{slot['kind']}'")
            for k in slot.get("options", []):
                check_skill(where, k)
        for term in o["skill_points"]:
            if not set(term["stats"]) <= set(CHARACTERISTICS):
                problems.append(f"{where}: bad formula term {term}")
    return problems


__all__ = [
    "Archetype", "CHARACTERISTICS", "GROUP_TOKENS", "RollTable", "TableEntry", "Talent",
    "archetype", "archetypes", "data_dir", "expand_skills", "occupations_path", "talent", "talents",
    "tables", "validate",
]
