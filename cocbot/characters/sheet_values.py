"""Read an investigator's backstory, equipment, money, skills and fellow investigators."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from cocbot.characters.models import Investigator
from cocbot.characters.skill_bases import skill_bases

BACKSTORY_KEYS = ("description", "ideology", "people", "locations", "possessions", "traits", "injuries",
                  "phobias", "tomes", "encounters")
CREDIT_RATING = "credit_rating"


@dataclass(frozen=True)
class Weapon:
    id: int
    name: str
    skill_key: str
    damage: Optional[str] = None
    attacks: Optional[str] = None
    range: Optional[str] = None
    ammo: Optional[str] = None
    malfunction: Optional[int] = None
    impales: Optional[int] = None          # 1 / 0 as the player set it; None: from its skill and name
    db_share: Optional[str] = None         # full / half / none from the weapons list; None: name and family
    ammo_capacity: Optional[int] = None    # the magazine's size (None: not given yet)


@dataclass(frozen=True)
class SheetRest:
    backstory: Mapping[str, str] = field(default_factory=dict)
    my_story: Optional[str] = None
    gear: Optional[str] = None
    portrait_url: Optional[str] = None
    cash: Optional[str] = None           # None: from Credit Rating
    assets: Optional[str] = None         # None: from Credit Rating
    weapons: Tuple[Weapon, ...] = ()
    armour: Optional[int] = None         # the investigator's own armour points (None: none given)
    key_connection: Optional[str] = None  # the backstory box marked as the key connection (a filled one)

    @property
    def backstory_filled(self) -> int:
        return sum(1 for k in BACKSTORY_KEYS if self.backstory.get(k))


@dataclass(frozen=True)
class Money:
    spending: str
    cash: str
    assets: Optional[str]                # None: no assets


def _dollars(n: int) -> str:
    return f"${n:,}"


def money_for(credit_rating: int) -> Money:
    """Spending level, cash and assets for a Credit Rating (Keeper Rulebook p. 47, the 1920s column; Pulp Cthulhu p. 42
    gives the same figures for the 1930s; docs/PULP.md 1.21). The modern-day column is not here."""
    cr = int(credit_rating or 0)
    if cr <= 0:
        return Money("$0.50", "$0.50", None)
    if cr >= 99:
        return Money(_dollars(5000), _dollars(50000), _dollars(5_000_000) + "+")
    for top, spend, cash_x, assets_x in ((9, 2, 1, 10), (49, 10, 2, 50), (89, 50, 5, 500), (98, 250, 20, 2000)):
        if cr <= top:
            return Money(_dollars(spend), _dollars(cr * cash_x), _dollars(cr * assets_x))
    raise AssertionError(cr)          # pragma: no cover


def credit_rating(conn: sqlite3.Connection, inv: Investigator) -> int:
    """The investigator's Credit Rating: its value, else its base."""
    if CREDIT_RATING in inv.skills:
        return int(inv.skills[CREDIT_RATING])
    return int(skill_bases(conn, inv).get(CREDIT_RATING) or 0)


def skill_values(conn: sqlite3.Connection, inv: Investigator, keys: Sequence[str]) -> Dict[str, int]:
    """The value of each skill: the investigator's own, else the skill's base for it."""
    bases: Optional[Dict[str, Optional[int]]] = None
    out: Dict[str, int] = {}
    for k in keys:
        if k in inv.skills:
            out[k] = int(inv.skills[k])
            continue
        if bases is None:
            bases = skill_bases(conn, inv)
        out[k] = int(bases.get(k) or 0)
    return out


def load(conn: sqlite3.Connection, investigator_id: int) -> SheetRest:
    r = conn.execute("SELECT backstory, my_story, gear, portrait_url, cash, assets, armour, key_connection FROM "
                     "investigators WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    if r is None:
        return SheetRest()
    try:
        boxes = json.loads(r[0]) if r[0] else {}
    except ValueError:
        boxes = {}
    boxes = {k: str(v) for k, v in boxes.items() if k in BACKSTORY_KEYS and v} if isinstance(boxes, dict) else {}
    key = r[7] if r[7] in boxes else None          # a mark on a box emptied since is no mark
    return SheetRest(boxes, r[1], r[2], r[3], r[4], r[5], tuple(load_weapons(conn, investigator_id)), r[6], key)


def load_weapons(conn: sqlite3.Connection, investigator_id: int) -> List[Weapon]:
    rows = conn.execute("SELECT weapon_id, name, skill_key, damage, attacks, weapon_range, ammo, malfunction, impales, "
                        "db_share, ammo_capacity FROM investigator_weapons WHERE investigator_id=? ORDER BY weapon_id",
                        (int(investigator_id),)).fetchall()
    return [Weapon(int(r[0]), r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10]) for r in rows]


def fellows(conn: sqlite3.Connection, investigator_id: int) -> List[Tuple[str, List[str]]]:
    """For each active campaign the investigator plays in: (campaign name, the other active participants'
    investigator names, in join order)."""
    out: List[Tuple[str, List[str]]] = []
    camps = conn.execute(
        "SELECT c.campaign_id, c.name FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id "
        "WHERE ci.investigator_id=? AND ci.status='active' AND c.status='active' ORDER BY c.campaign_id",
        (int(investigator_id),)).fetchall()
    for cid, name in camps:
        others = [r[0] for r in conn.execute(
            "SELECT i.name FROM campaign_investigators ci JOIN investigators i ON i.investigator_id = ci.investigator_id "
            "WHERE ci.campaign_id=? AND ci.status='active' AND ci.investigator_id<>? ORDER BY utc_epoch(ci.joined_at) NULLS LAST, "
            "ci.investigator_id", (int(cid), int(investigator_id)))]
        out.append((name, others))
    return out


WEAPONS_MAX = 20       # a select menu lists 25; the Story & gear page shows them all within Discord's limits
CAPACITY_MAX = 999


def one_use(value: object) -> bool:
    return str(value).strip().casefold() in ("one use", "one-use", "single use", "single-use", "1 use", "一次", "一次性")


def damage_bonus_of(inv) -> Optional[str]:
    """The investigator's damage bonus as the sheet shows it (`+1D4`, `-1`, `0`); None without STR or SIZ."""
    if inv is None:
        return None
    return inv.derived().damage_bonus
