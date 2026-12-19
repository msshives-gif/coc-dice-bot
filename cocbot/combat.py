"""Lane CB: weapon damage, armour, range and automatic fire (Keeper Rulebook pp. 103-116; docs/ROLLS.md "Combat").

No Discord here: the rules and the stored rows. apps/discord_bot/combat_views.py draws them.

* What a skill is in combat (family): a Fighting skill (skill category 'combat') is melee, a Firearms skill (category
  'shooting') a firearm, Throw thrown; Firearms (Bow) is ranged with half the damage bonus (ours, from the weapons
  table's bow entry).
* A damage formula as the sheet holds it (parse_formula): dice, numbers and DB (1/2DB, DB/2 or a half sign for half),
  joined by + or -; 2D6/1D6/1D3 (damage by range) is three formulas. Anything else is "roll it by hand".
* The damage of one hit (roll_hit): normal, the maximum (an Extreme success, blunt), or the maximum plus another roll of
  the weapon's dice (an Extreme success with a weapon that impales).
* Volleys of automatic fire (volleys): the size, the penalty dice and the difficulty step of each.
* Stored: the range a check was asked at (combat_ranges), each damage roll (combat_damage, once per roll and weapon),
  the armour a Keeper typed on it and whom it was applied to (migration 121).
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from cocbot.mechanics import dice

MELEE, FIREARM, THROWN, BOW = "melee", "firearm", "thrown", "bow"
RANGED = (FIREARM, THROWN, BOW)
BANDS = ("normal", "long", "very_long", "point_blank")
AUTO_SKILLS = ("submachine_gun", "machine_gun")
NO_IMPALE_SKILLS = ("flamethrower", "heavy_weapon")      # burns and blasts (ours)
IMPALE_SKILLS = ("sword", "spear", "axe")                # Fighting skills whose weapons are edged or pointed (ours)
# words in a weapon's name that mean it impales by default (the player can say otherwise on the weapon's form)
IMPALE_WORDS = ("knife", "dagger", "sword", "sabre", "saber", "rapier", "spear", "axe", "hatchet", "arrow", "bolt",
                "bayonet", "blade", "machete", "stiletto", "pike", "lance", "javelin", "harpoon", "trident",
                "cleaver", "katana", "dart", "razor", "sickle", "scythe",
                "刀", "剑", "矛", "斧", "箭", "匕首", "刺刀", "戟")
# "Automatic" in a weapon's attacks text (docs/ROLLS.md "Automatic fire"): the word burst, or auto / automatic / full
# auto as a word of its own, never as part of semi-automatic, semi-auto or autoloading; 连发, 点射, 全自动, or 自动 not
# as part of 半自动 or 自动装填
_AUTO_EN = re.compile(r"\bbursts?\b|(?<![\w-])(?<!semi )(?:full[\s-]*)?auto(?:matic)?\b(?![-\s]?load)", re.IGNORECASE)
_AUTO_ZH = re.compile(r"连发|連發|点射|點射|全自[动動]|(?<!半)自[动動](?!装填|裝填)")
_DASHES = re.compile(r"[\u00ad\u2010-\u2015\u2212\u2043\ufe58\ufe63\uff0d\u2e3a\u2e3b]")


def _attacks_normal(text: str) -> str:
    """Fix Z: the attacks text as the patterns read it: full-width forms made plain (NFKC), every hyphen, dash and minus
    sign a hyphen, every run of spaces (non-breaking ones too) one space."""
    t = unicodedata.normalize("NFKC", text or "")
    t = _DASHES.sub("-", t)
    t = re.sub(r"\s+", " ", t)
    return re.sub(r"(?<=[^\W\d_]) ?- ?(?=[^\W\d_])", "-", t)    # fix FX2: "semi - auto" is semi-auto (between words)
UNARMED = "1D3+DB"
MAX_ARMOUR = 99
MAX_BULLETS = 100


# --- what a skill is ------------------------------------------------------------------------------------------

def family(conn: sqlite3.Connection, skill_key: Optional[str]) -> Optional[str]:
    """melee, firearm, thrown or bow for a combat skill (its category, or its key), else None."""
    if not skill_key:
        return None
    if skill_key == "throw":
        return THROWN
    if skill_key == "bow":
        return BOW
    r = conn.execute("SELECT category_key FROM skill_defs WHERE key=?", (skill_key,)).fetchone()
    if r is None:
        return None
    return {"combat": MELEE, "shooting": FIREARM}.get(r[0])


def ranged(conn: sqlite3.Connection, skill_key: Optional[str]) -> bool:
    return family(conn, skill_key) in RANGED


def db_share(fam: Optional[str]) -> str:
    """How much of the damage bonus a hit adds: full (melee), half (thrown, bow) or none (firearms)."""
    return {MELEE: "full", THROWN: "half", BOW: "half"}.get(fam or "", "none")


def name_impales(name: str) -> bool:
    """A word of IMPALE_WORDS in the name: an English word as a whole word or a word's start ('knives' does not
    match, 'axes' does), a Chinese one anywhere."""
    low = (name or "").casefold()
    words = [w for w in re.split(r"[^\w]+", low) if w]
    for w in IMPALE_WORDS:
        if w.isascii():
            if any(x == w or x.startswith(w) for x in words):
                return True
        elif w in low:
            return True
    return False


def impales(fam: Optional[str], skill_key: Optional[str], name: str, setting: Optional[int]) -> bool:
    """Whether a weapon can impale: the player's yes/no on the weapon when given; else firearms and bows do (not a
    flamethrower or a heavy weapon), Sword, Spear and Axe do, and any other weapon whose name has one of IMPALE_WORDS."""
    if setting is not None:
        return bool(setting)
    if fam in (FIREARM, BOW):
        return skill_key not in NO_IMPALE_SKILLS
    if skill_key in IMPALE_SKILLS:
        return True
    return name_impales(name)


def automatic(skill_key: Optional[str], attacks: Optional[str]) -> bool:
    """A weapon that fires bursts or full auto: the Submachine Gun or Machine Gun skill, or attacks text naming it."""
    if skill_key in AUTO_SKILLS:
        return True
    text = _attacks_normal(attacks or "")
    return bool(_AUTO_EN.search(text) or _AUTO_ZH.search(re.sub(r"[\s-]+", "", text)))


# --- formulas -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Term:
    sign: int
    kind: str              # dice | num | db | hdb
    count: int = 0
    sides: int = 0
    value: int = 0


_TERM = re.compile(r"([+-]?)(?:(\d*)D(\d+)|(HDB)|(DB)|(\d+))")


def _normal(text: str) -> str:
    t = (text or "").upper().replace(" ", "").replace("＋", "+").replace("－", "-").replace("–", "-")
    for half in ("½DB", "DB/2", "HALFDB", "1/2DB"):
        t = t.replace(half, "HDB")
    return t


def _parse_one(t: str) -> Optional[List[Term]]:
    if not t:
        return None
    pos, out = 0, []
    while pos < len(t):
        m = _TERM.match(t, pos)
        if not m or m.end() == pos or (pos > 0 and not m.group(1)):
            return None
        sign = -1 if m.group(1) == "-" else 1
        if m.group(3) is not None:
            count = int(m.group(2)) if m.group(2) else 1
            sides = int(m.group(3))
            if count < 1 or sides < 1 or count > dice.MAX_DICE_COUNT or sides > dice.MAX_DIE_SIDES:
                return None
            out.append(Term(sign, "dice", count, sides))
        elif m.group(4):
            out.append(Term(sign, "hdb"))
        elif m.group(5):
            out.append(Term(sign, "db"))
        else:
            if len(m.group(6)) > 4:
                return None
            out.append(Term(sign, "num", value=int(m.group(6))))
        pos = m.end()
    if not any(x.kind in ("dice", "num") for x in out) or sum(x.count for x in out) > dice.MAX_DICE_COUNT:
        return None
    return out


def parse_formula(text: Optional[str]) -> Optional[List[List[Term]]]:
    """The formula's alternatives (one, or one per range band for 2D6/1D6/1D3); None: the bot cannot read it."""
    t = _normal(text or "")
    if not t:
        return None
    out = []
    for p in t.split("/"):
        one = _parse_one(p)
        if one is None:
            return None
        out.append(one)
    return out


def band_formula(alts: List[List[Term]], band: Optional[str]) -> Tuple[List[Term], int]:
    """The alternative for the range band (normal and point-blank the first, long the second, very long the third;
    the last when fewer are given: ours) and its index."""
    i = {"long": 1, "very_long": 2}.get(band or "", 0)
    i = min(i, len(alts) - 1)
    return alts[i], i


def term_text(t: Term) -> str:
    return {"dice": f"{t.count}D{t.sides}", "num": str(t.value), "db": "DB", "hdb": "½DB"}[t.kind]


def formula_text(terms: Sequence[Term]) -> str:
    out = ""
    for i, t in enumerate(terms):
        out += ("-" if t.sign < 0 else "" if i == 0 else "+") + term_text(t)
    return out


# --- the damage bonus -----------------------------------------------------------------------------------------

_DBRE = re.compile(r"^([+-]?)(?:(\d+)D(\d+)|(\d+))$", re.IGNORECASE)


def db_terms(bonus: Optional[str], share: str) -> Optional[List[Term]]:
    """The damage bonus as terms at the share given (half: an even number of dice halved, 2D6 is 1D6; else a die's
    sides halved, 1D4 is 1D2 and 1D6 is 1D3; a number halved toward 0: ours). [] for none or 0; None when the bonus
    is unknown (no STR or SIZ)."""
    if share == "none":
        return []
    if bonus is None:
        return None
    m = _DBRE.match(str(bonus).strip())
    if not m:
        return None
    sign = -1 if m.group(1) == "-" else 1
    if m.group(2) is not None:
        count, sides = int(m.group(2)), int(m.group(3))
        if share == "half":
            if count > 1 and count % 2 == 0:
                count //= 2
            elif sides % 2 == 0:
                sides //= 2
            elif count > 1:
                count //= 2
        return [Term(sign, "dice", count, sides)]
    n = int(m.group(4))
    if share == "half":
        n = n // 2
    return [Term(sign, "num", value=n)] if n else []


def bonus_for(fam: Optional[str], damage_bonus: Optional[str]) -> Tuple[Optional[List[Term]], str]:
    """(the bonus terms, the share used). Melee always adds the full bonus, whether the formula writes DB or not;
    thrown weapons and bows add half; firearms none, even when the formula writes DB (the post says so)."""
    share = db_share(fam)
    return db_terms(damage_bonus, share), share


# --- rolling one hit ------------------------------------------------------------------------------------------

NORMAL, MAXIMUM, IMPALE = "normal", "max", "impale"


def _part(kind: str, t: Term, how: str) -> dict:
    """One shown part: kind weapon|db|extra; how roll|max|min|num; dice: each die rolled. At the maximum a subtracted
    die gives its least (1 a die), so the hit is at its most."""
    rolled: List[int] = []
    if t.kind == "dice":
        if how == "roll":
            rolled = dice.roll_dice(t.count, t.sides)
            total = sum(rolled)
        elif t.sign < 0:
            how, total = "min", t.count
        else:
            total = t.count * t.sides
    else:
        how, total = "num", t.value
    return {"k": kind, "how": how, "expr": term_text(t), "dice": rolled, "v": t.sign * total, "neg": t.sign < 0}


def roll_hit(weapon: Sequence[Term], bonus: Optional[List[Term]], kind: str = NORMAL) -> dict:
    """One hit: every part shown and the total (never below 0: ours). bonus: the damage bonus at its share ([]: none;
    None: unknown, said on the post). MAXIMUM and IMPALE take the weapon and the bonus at their maximum; IMPALE adds
    another roll of the weapon's dice (its dice added, not subtracted ones, not its numbers, not the bonus; ours). A
    formula that subtracts DB ("1D6-DB") subtracts the bonus."""
    how = "roll" if kind == NORMAL else "max"
    own = [t for t in weapon if t.kind not in ("db", "hdb")]
    db_sign = next((t.sign for t in weapon if t.kind in ("db", "hdb")), 1)
    parts = [_part("weapon", t, how) for t in own]
    parts += [_part("db", Term(t.sign * db_sign, t.kind, t.count, t.sides, t.value), how) for t in bonus or ()]
    if kind == IMPALE:
        parts += [_part("extra", t, "roll") for t in own if t.kind == "dice" and t.sign > 0]
    return {"kind": kind, "parts": parts, "total": max(0, sum(p["v"] for p in parts)), "db_unknown": bonus is None}


def through(total: int, armour: Optional[int]) -> int:
    return max(0, int(total) - int(armour or 0))


# --- automatic fire -------------------------------------------------------------------------------------------

DIFFS = ("regular", "hard", "extreme")


@dataclass(frozen=True)
class Volley:
    number: int
    bullets: int
    bonus_penalty: int
    difficulty: Optional[str]          # None: past Extreme, the volley cannot hit (not rolled)


def volley_size(skill_value: int) -> int:
    """The tens digit of the skill, at least 3."""
    return max(3, int(skill_value) // 10)


def volleys(bullets: int, skill_value: int, bonus_penalty: int = 0, difficulty: str = "regular") -> List[Volley]:
    """The volleys of the bullets: 1 to 3 is one burst; else volleys of volley_size (the last may be smaller). The
    first at the dice and difficulty asked; each further one a penalty die more; where that would pass two penalty dice
    the roll keeps two and the difficulty goes up a step; past Extreme it cannot hit."""
    bullets = int(bullets)
    size = bullets if bullets <= 3 else volley_size(skill_value)
    out: List[Volley] = []
    left, n = bullets, 0
    base = DIFFS.index(difficulty)
    while left > 0:
        b = min(size, left)
        net = int(bonus_penalty) - n
        steps = 0
        if net < -2:
            steps, net = -2 - net, -2
        d = base + steps
        out.append(Volley(n + 1, b, net, DIFFS[d] if d < len(DIFFS) else None))
        left -= b
        n += 1
    return out


def volley_hits(bullets: int, met: bool, extreme: bool, difficulty: Optional[str], natural: int) -> Tuple[int, int]:
    """(bullets that hit, of them impaling). A success: half (rounded down, at least 1); an Extreme success: all, the
    first half impaling; with the difficulty already Extreme the best is the plain hit, except a natural 01 (ours)."""
    if not met or difficulty is None:
        return 0, 0
    half = max(1, bullets // 2)
    if extreme and (difficulty != "extreme" or natural == 1):
        return bullets, half
    return half, 0


def plain_ammo(ammo: Optional[str]) -> Optional[int]:
    s = (ammo or "").strip()
    return int(s) if s.isdigit() else None


def malfunctioned(natural: int, natural_fumble: bool, malfunction: Optional[int]) -> bool:
    """A fumble (as every check judges it), or a roll at or above the weapon's malfunction number (ours)."""
    return bool(natural_fumble) or (malfunction is not None and int(natural) >= int(malfunction))


# --- stored rows ----------------------------------------------------------------------------------------------

def record_range(conn: sqlite3.Connection, roll_id: int, band: str) -> None:
    conn.execute("INSERT OR IGNORE INTO combat_ranges (roll_id, band) VALUES (?, ?)", (int(roll_id), band))
    conn.commit()


def range_of(conn: sqlite3.Connection, roll_id: int) -> Optional[str]:
    """The range the roll was asked at: its own, else that of the roll it stands in for (a talent applied after the
    roll, a pushed roll: cocbot.pulp.roll_talents.chain), newest first."""
    from cocbot.pulp.roll_talents import chain
    for rid in reversed(chain(conn, int(roll_id))):
        r = conn.execute("SELECT band FROM combat_ranges WHERE roll_id=?", (int(rid),)).fetchone()
        if r:
            return r[0]
    return None


def damage_rolled(conn: sqlite3.Connection, roll_id: int) -> bool:
    """Fix Z: damage was rolled from this result: a damage row for the roll whose formula the bot could read (a formula
    it cannot read rolls nothing: the player rolls by hand, so the roll can still change)."""
    rows = conn.execute("SELECT detail_json FROM combat_damage WHERE roll_id=? AND request_key LIKE 'dmg:%'",
                        (int(roll_id),)).fetchall()
    return any(not json.loads(r[0] or "{}").get("unreadable") for r in rows)


def luck_refusal(conn: sqlite3.Connection, roll_id: int) -> Optional[str]:
    """Why Luck cannot change this roll (a message code; None: nothing here stops it): its damage was already rolled
    from this result, or it is a volley of automatic fire (no Luck there: ours)."""
    if damage_rolled(conn, roll_id):
        return "cb_luck_after_damage"
    r = conn.execute("SELECT detail_json FROM combat_damage WHERE request_key LIKE 'auto:%' AND roll_id<=? "
                     "ORDER BY roll_id DESC LIMIT 1", (int(roll_id),)).fetchone()
    if r and any(v.get("roll_id") == int(roll_id) for v in json.loads(r[0] or "{}").get("volleys") or ()):
        return "cb_luck_auto"
    return None


@dataclass
class Damage:
    id: int
    key: str
    roll_id: Optional[int]
    user_id: str
    campaign_id: Optional[int]
    investigator_id: Optional[int]
    weapon_name: str
    detail: dict
    armour: Optional[int] = None
    applied_to: Optional[int] = None
    applied_by: Optional[str] = None

    @property
    def hits(self) -> List[dict]:
        return list(self.detail.get("hits") or [])


_DCOLS = ("damage_id, request_key, roll_id, user_id, campaign_id, investigator_id, weapon_name, detail_json, armour, "
          "applied_to, applied_by")


def _damage(r) -> Damage:
    return Damage(int(r[0]), r[1], r[2], str(r[3]), r[4], r[5], r[6], json.loads(r[7] or "{}"), r[8], r[9], r[10])


def damage_by_key(conn: sqlite3.Connection, key: str) -> Optional[Damage]:
    r = conn.execute(f"SELECT {_DCOLS} FROM combat_damage WHERE request_key=?", (key,)).fetchone()
    return _damage(r) if r else None


def damage_by_id(conn: sqlite3.Connection, damage_id: int) -> Optional[Damage]:
    r = conn.execute(f"SELECT {_DCOLS} FROM combat_damage WHERE damage_id=?", (int(damage_id),)).fetchone()
    return _damage(r) if r else None


def store_damage(conn: sqlite3.Connection, key: str, roll_id: Optional[int], user_id: object,
                 campaign_id: Optional[int], investigator_id: Optional[int], weapon_name: str, detail: dict,
                 commit: bool = True) -> Tuple[Damage, bool]:
    """(the row, whether it is new). A key already stored keeps its first roll."""
    cur = conn.execute("INSERT OR IGNORE INTO combat_damage (request_key, roll_id, user_id, campaign_id, "
                       "investigator_id, weapon_name, detail_json) VALUES (?,?,?,?,?,?,?)",
                       (key, roll_id, str(user_id), campaign_id, investigator_id, weapon_name,
                        json.dumps(detail, ensure_ascii=False, sort_keys=True)))
    new = bool(cur.rowcount)
    if commit:
        conn.commit()
    return damage_by_key(conn, key), new  # type: ignore[return-value]


def set_armour(conn: sqlite3.Connection, damage_id: int, armour: Optional[int], actor: object) -> None:
    conn.execute("UPDATE combat_damage SET armour=?, armour_by=? WHERE damage_id=?", (armour, str(actor), int(damage_id)))
    conn.commit()


def claim_apply(conn: sqlite3.Connection, damage_id: int, investigator_id: int, actor: object) -> bool:
    """Marks the damage applied (inside the caller's transaction); False when it already was."""
    cur = conn.execute("UPDATE combat_damage SET applied_to=?, applied_by=?, "
                       "applied_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE damage_id=? AND applied_to IS NULL",
                       (int(investigator_id), str(actor), int(damage_id)))
    return bool(cur.rowcount)


def clean_armour(value: object) -> Optional[int]:
    """0-99; blank is None; anything else raises ValueError."""
    s = str(value if value is not None else "").strip()
    if not s:
        return None
    n = int(s)
    if not 0 <= n <= MAX_ARMOUR:
        raise ValueError(s)
    return n


__all__ = ["AUTO_SKILLS", "BANDS", "Damage", "IMPALE", "IMPALE_WORDS", "MAXIMUM", "NORMAL", "Volley", "automatic",
           "band_formula", "bonus_for", "claim_apply", "clean_armour", "damage_by_id", "damage_by_key", "db_share",
           "damage_rolled", "db_terms", "family", "formula_text", "impales", "luck_refusal", "malfunctioned", "parse_formula",
           "plain_ammo", "range_of", "ranged", "record_range", "roll_hit", "set_armour", "store_damage", "through", "volley_hits",
           "volley_size", "volleys"]
