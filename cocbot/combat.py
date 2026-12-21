"""Weapon damage, armour, range and automatic fire (Keeper Rulebook pp. 103-116; docs/ROLLS.md "Combat").

No Discord here: the rules and the stored rows. apps/discord_bot/play/combat/combat_result.py supplies the check lines,
apps/discord_bot/play/combat/damage_views.py builds the damage controls and apps/discord_bot/play/combat/combat_views.py draws the posts.

* What a skill is in combat (family): a Fighting skill (skill category 'combat') is melee, a Firearms skill (category
  'shooting') a firearm, Throw thrown; Firearms (Bow) is ranged with half the damage bonus (ours, from the weapons
  table's bow entry).
* A damage formula as the sheet holds it (parse_formula): dice, numbers and DB (1/2DB, DB/2 or a half sign for half),
  joined by + or -; 2D6/1D6/1D3 (damage by range) is three formulas. Anything else is "roll it by hand".
* The damage of one hit (roll_hit): normal, the maximum (an Extreme success, blunt), or the maximum plus another damage
  roll of the weapon (an Extreme success with a weapon that impales). What impales and how much damage bonus
  a weapon adds follow its formula and its name (data/combat_weapons.json) before its family; an opposed roll that is
  an attack (attack_case); weapon malfunction thresholds (jammed).
* Volleys of automatic fire (volleys): the size, the penalty dice and the difficulty step of each.
* Stored: the range a check was asked at (combat_ranges), each damage roll (combat_damage, once per roll and weapon),
  the armour a Keeper typed on it and whom it was applied to (migration 121).
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from cocbot.campaigns import event_kinds as ek
from cocbot.rolls.outcome import outcome
from cocbot.mechanics import dice
from cocbot.mechanics.checks import SuccessLevel
from cocbot.i18n import Msg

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
_AUTO_EN = re.compile(r"\bbursts?\b|(?<![\w-])(?<!semi )(?:full(?:y)?[\s-]*)?auto(?:matic)?\b(?![-\s]?load)", re.IGNORECASE)
_AUTO_ZH = re.compile(r"连发|連發|点射|點射|全自[动動]|(?<!半)自[动動](?!装填|裝填)")
_DASHES = re.compile(r"[\u00ad\u2010-\u2015\u2212\u2043\ufe58\ufe63\uff0d\u2e3a\u2e3b]")


def _attacks_normal(text: str) -> str:
    """The attacks text as the patterns read it: full-width forms made plain (NFKC), every hyphen, dash and minus
    sign a hyphen, every run of spaces (non-breaking ones too) one space."""
    t = unicodedata.normalize("NFKC", text or "")
    t = _DASHES.sub("-", t)
    t = re.sub(r"\s+", " ", t)
    # Keep the size in both readers (the burst itself and the separate-shot limit).
    if "点射" in t or "點射" in t or "连发" in t or "連發" in t:
        t = t.translate(str.maketrans("二两兩三", "2223"))
        t = re.sub(r"([23])\s*[连連](?:[发發]|[点點]射)", r"\1点射", t)
    return re.sub(r"(?<=[^\W\d_]) ?- ?(?=[^\W\d_])", "-", t)    # "semi - auto" is semi-auto (between words)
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


def _plural_forms(word: str) -> Tuple[str, ...]:
    """The plain English plurals of a name word: +s, +es, and f / fe to ves (knife, knives)."""
    out = [word + "s", word + "es"]
    if word.endswith("fe"):
        out.append(word[:-2] + "ves")
    elif word.endswith("f"):
        out.append(word[:-1] + "ves")
    return tuple(out)


def name_impales(name: str) -> bool:
    """A word of IMPALE_WORDS in the name: an English word as a whole word, a word's start ('axes') or a plain plural
    ('knives'), a Chinese one anywhere."""
    low = (name or "").casefold()
    words = [w for w in re.split(r"[^\w]+", low) if w]
    for w in IMPALE_WORDS:
        if w.isascii():
            if any(x == w or x.startswith(w) or x in _plural_forms(w) for x in words):
                return True
        elif w in low:
            return True
    return False


def impales(fam: Optional[str], skill_key: Optional[str], name: str, setting: Optional[int],
            formula: Optional[str] = None) -> bool:
    return impales_why(fam, skill_key, name, setting, formula)[0]


# --- what the weapons tables say of a weapon by its name (data/combat_weapons.json) ---------------------

_WEAPONS_FILE = Path(__file__).resolve().parents[1] / "data" / "combat_weapons.json"
_weapon_rows: Optional[List[dict]] = None


def _weapon_table() -> List[dict]:
    global _weapon_rows
    if _weapon_rows is None:
        _weapon_rows = list(json.loads(_WEAPONS_FILE.read_text(encoding="utf-8")).get("weapons") or [])
    return _weapon_rows


def _name_has(name: str, word: str) -> bool:
    """An English word as a whole word or its plural ("slug", "slugs", "knives", not "slugger"), a Chinese one
    anywhere."""
    low = (name or "").casefold()
    if word.isascii():
        return any(x == word or x in _plural_forms(word) for x in re.split(r"[^\w]+", low) if x)
    return word in low


def weapon_default(name: Optional[str]) -> Optional[dict]:
    """The first entry of data/combat_weapons.json whose names the weapon's name holds (its impales yes/no, its db
    full/half/none, and the name matched as 'match'), else None."""
    for row in _weapon_table():
        for word in row.get("names") or ():
            if _name_has(name or "", str(word).casefold()):
                return dict(row, match=row["names"][0], match_zh=next(
                    (w for w in row["names"] if not str(w).isascii()), row["names"][0]))
    return None


def is_chainsaw(name: Optional[str]) -> bool:
    """The weapon is one the weapons tables mark as a chainsaw (Keeper Rulebook p. 406, Pulp
    Cthulhu p. 262). By identity, not by a word in the name: the weapon's whole name is one of the
    names of a data/combat_weapons.json entry with "fumble": "double", or of a data/combat_weapon_list.json entry marked
    so ("Chainsaw Charlie's knife" is not a chainsaw)."""
    low = (name or "").strip().casefold()
    if not low:
        return False
    if any(row.get("fumble") == "double" and low in (str(w).casefold() for w in row.get("names") or ())
           for row in _weapon_table()):
        return True
    from cocbot import weapon_list
    return any(w.get("fumble") == "double" and low in (str(w.get("en", "")).casefold(), str(w.get("zh", "")).casefold())
               for w in weapon_list.weapons())


def chainsaw_fumble_min(basis: int, rules) -> int:
    """The lowest roll that is a fumble with a chainsaw: twice the usual fumble chance for this roll (the band of
    cocbot.mechanics.checks.success_level doubled downward from 100: 96-100 becomes 91-100, 100 alone becomes 99-100;
    the counting is ours)."""
    usual = (101 - int(rules.fumble_low_skill_min)) if int(basis) < int(rules.fumble_low_skill_threshold) else 1
    return 101 - 2 * usual


def chainsaw_fumbled(natural: int, basis: int, rules) -> bool:
    return int(natural) > int(rules.critical_max) and int(natural) >= chainsaw_fumble_min(basis, rules)


def chainsaw_level(pick, natural: int, required: int, rules, level):
    """The level of a roll made with a chainsaw (the weapon picked before the roll,
    cocbot.combat_pick): a fumble across the doubled range. A roll made under the dual-wielding
    option (the pick marked dual): a fumble across that option's band (dual_fumble_min)."""
    if level in (SuccessLevel.FUMBLE, SuccessLevel.CRITICAL) or pick is None:
        return level
    if getattr(pick, "dual", False) and dual_fumbled(natural, required, rules):
        return SuccessLevel.FUMBLE
    if not is_chainsaw(pick.name):
        return level
    return SuccessLevel.FUMBLE if chainsaw_fumbled(natural, required, rules) else level


THROW_SKILL = "throw"


def thrown_weapon(pick) -> bool:
    """(the owner's decision): a Throw made with a weapon, the weapon question answered with one from
    the sheet or the list. Such a Throw is an attack (Keeper Rulebook p. 108); a Throw with no weapon (answered "no
    weapon", or not asked) follows the skill's own entry (p. 77)."""
    return pick is not None and getattr(pick, "source", None) in ("sheet", "list")


def band_dice(band: Optional[str], bonus_penalty: int, difficulty: str, shot: bool = False,
              throw: bool = False, thrown_weapon: bool = False, *, pick=None) -> Tuple[int, str]:
    """The dice and the required difficulty a range band gives a check (Keeper Rulebook p. 112): long range Hard, very
    long Extreme (never lower than asked), point-blank a bonus die except for long weapons (p. 127).
    ``shot``, a shotgun firing shot
    (cocbot.combat.spreading_shot; Keeper Rulebook p. 65): no rise at long or very long range, the damage band falls.
    ``throw``, a Throw roll, by its own entry (Keeper Rulebook p. 77; cocbot.combat.throw_band_dice);
    ``thrown_weapon``, a Throw with a weapon, as an attack (p. 108)."""
    if throw:
        return throw_band_dice(band, bonus_penalty, difficulty, weapon=thrown_weapon)
    order = ("regular", "hard", "extreme")
    bp = int(bonus_penalty)
    if shot and band in ("long", "very_long"):
        return bp, difficulty
    if band == "long":
        difficulty = order[max(order.index(difficulty), 1)]
    elif band == "very_long":
        difficulty = "extreme"
    elif band == "point_blank" and not (pick and pick.long_weapon):
        bp = bp + 1
    return bp, difficulty


def throw_band_dice(band: Optional[str], bonus_penalty: int, difficulty: str,
                    weapon: bool = False) -> Tuple[int, str]:
    """(Keeper Rulebook p. 77, Investigator Handbook p. 119): a Throw roll's range by the skill's own
    entry, not the firearms ladder: normal is the base distance (STR/5 yards), long the extended one (to STR/2 yards)
    with one penalty die and no rise in difficulty. Very long and point-blank are bands the entry does not have: refused
    in words (InvalidState), nothing rolled. ``weapon``, a thrown weapon's attack (thrown_weapon):
    the difficulty as for a firearm (p. 108) from the base range STR/5 yards (the weapons tables' figure, pp. 401-405):
    long Hard, very long Extreme. Point-blank stays refused: p. 108 sets only the difficulty as for a firearm, and the
    point-blank bonus die is one of the firearm's modifiers (p. 113) it does not extend (ours)."""
    from cocbot.characters.service import InvalidState
    bp = int(bonus_penalty)
    if weapon:
        if band == "point_blank":
            raise InvalidState(Msg("fx16t_throw_weapon_pb"))
        order = ("regular", "hard", "extreme")
        if band == "long":
            difficulty = order[max(order.index(difficulty), 1)]
        elif band == "very_long":
            difficulty = "extreme"
        return bp, difficulty
    if band in ("very_long", "point_blank"):
        raise InvalidState(Msg("b16d_throw_band"))
    if band == "long":
        bp -= 1
    return bp, difficulty


def throw_distances(strength: Optional[int]) -> Optional[Tuple[int, int, int]]:
    """(Keeper Rulebook p. 77): (base STR/5, extended STR/2, the heavy-object weight STR/10 in pounds)
    for a STR, rounded down (ours); None without a STR."""
    if strength is None:
        return None
    s = int(strength)
    return s // 5, s // 2, s // 10


def dual_fumble_min(required: int) -> int:
    """(Pulp Cthulhu p. 71, an optional rule): the lowest fumble of an attack made with a weapon in
    each hand, by the number the roll has to reach (the skill after the difficulty): 96 when that is 50 or more, 90
    below 50. The campaign's own fumble setting does not narrow it (ours: the option was chosen for this attack)."""
    return 96 if int(required) >= 50 else 90


def dual_fumbled(natural: int, required: int, rules) -> bool:
    return int(natural) > int(rules.critical_max) and int(natural) >= dual_fumble_min(required)


def impales_why(fam: Optional[str], skill_key: Optional[str], name: str, setting: Optional[int],
                formula: Optional[str] = None, *, ruleset=None) -> Tuple[bool, str, Optional[dict]]:
    """Whether a weapon can impale, and why (the source said on the damage post): 'sheet' (the player's yes/no on the
    weapon), 'name' (data/combat_weapons.json: shotgun shot, a crossbow, a garrote...; the entry third), 'shot' (a
    firearm with damage by range, 2D6/1D6/1D3: a shotgun's shot, ours), else 'family' (firearms and bows impale, not a
    flamethrower or a heavy weapon), 'skill' (Sword, Spear, Axe) or 'word' (a word of IMPALE_WORDS in the name), and
    'none' for a weapon none of these makes impale."""
    if setting is not None:
        return bool(setting), "sheet", None
    from cocbot import weapon_list as WL
    entry = WL.matching(skill_key, name)
    if WL.blast_radius(entry):
        return WL.values(entry, ruleset)["impales"] == "yes", "catalogue", None
    row = weapon_default(name)
    if row is not None and row.get("impales") in ("yes", "no"):
        return row["impales"] == "yes", "name", row
    if fam == FIREARM and len(parse_formula(formula) or []) > 1:
        return False, "shot", None
    if fam in (FIREARM, BOW):
        return skill_key not in NO_IMPALE_SKILLS, "family", None
    if skill_key in IMPALE_SKILLS:
        return True, "skill", None
    return (True, "word", None) if name_impales(name) else (False, "none", None)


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
    for word in EXTRA_WORDS:               # "+burn", "+stun" are the Keeper's (formula_extras), not dice
        t = t.replace("+" + word.upper(), "")
    return t


EXTRA_WORDS = ("burn", "stun")


def formula_extras(text: Optional[str]) -> List[str]:
    """The words of a weapons-table formula that are not dice ("1D6+burn", "1D3+stun"): the bot rolls the
    dice and the post says the Keeper applies these."""
    t = (text or "").upper().replace(" ", "")
    return [w for w in EXTRA_WORDS if "+" + w.upper() in t]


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


def spreading_shot(skill_key: Optional[str], damage: Optional[str]) -> bool:
    """(Keeper Rulebook pp. 65, 406; Investigator Handbook p. 107): a Rifle/Shotgun weapon whose damage
    changes with range (a shotgun firing shot, `4D6/2D6/1D6`): its chance to hit stays at long and very long range and
    only the damage falls. A slug (one damage figure) is an ordinary firearm. Told by the skill and the formula, as
    shotgun() tells a shotgun."""
    return skill_key == BARREL_SKILL and len(parse_formula(damage or "") or []) > 1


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
    """(the bonus terms, the share used) by the family alone: melee full, thrown weapons and bows half, firearms
    none."""
    share = db_share(fam)
    return db_terms(damage_bonus, share), share


def share_why(fam: Optional[str], terms: Sequence[Term], name: Optional[str],
              setting: Optional[str] = None, *, skill=None) -> Tuple[str, str]:
    """(the share of the damage bonus a weapon adds, why). A firearm adds none, even when its formula writes
    DB ('family'; the post says so). Else a formula that writes its damage bonus is used as written: DB full, half DB
    half ('formula'); a formula that writes none takes the weapon's entry in data/combat_weapons.json by name ('name':
    a crossbow, a chainsaw, a torch add none, a whip half) and else the family's share ('family': melee full, thrown
    weapons and bows half)."""
    if fam == FIREARM:
        return "none", "family"
    written = next((t.kind for t in terms if t.kind in ("db", "hdb")), None)
    if written is not None:
        return ("full" if written == "db" else "half"), "formula"
    if setting in ("full", "half", "none"):              # the weapon's own (from the weapons list)
        return setting, "sheet"
    from cocbot import weapon_list as WL
    entry = WL.matching(skill, name)
    if WL.blast_radius(entry):
        return entry["db"], "catalogue"
    row = weapon_default(name)
    if row is not None and row.get("db") in ("full", "half", "none"):
        return row["db"], "name"
    return db_share(fam), "family"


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


def roll_hit(weapon: Sequence[Term], bonus: Optional[List[Term]], kind: str = NORMAL,
             extra_die: Optional[Term] = None) -> dict:
    """One hit: every part shown and the total (never below 0: ours). bonus: the damage bonus at its share ([]: none;
    None: unknown, said on the post). MAXIMUM and IMPALE take the weapon and the bonus at their maximum; IMPALE adds
    another damage roll of the weapon: its dice rolled and its fixed numbers, not the bonus (the Keeper
    Rulebook's worked example on p. 118 adds the Thompson's +2 again). A formula that subtracts DB ("1D6-DB")
    subtracts the bonus. extra_die is Heavy Hitter's die (heavy_hitter_die), rolled with the weapon's dice (at
    its maximum on an Extreme hit, ours); an impale's further roll is the weapon's own damage, without it (ours)."""
    how = "roll" if kind == NORMAL else "max"
    own = [t for t in weapon if t.kind not in ("db", "hdb")]
    db_sign = next((t.sign for t in weapon if t.kind in ("db", "hdb")), 1)
    parts = [_part("weapon", t, how) for t in own]
    if extra_die is not None:
        parts.append(_part("hh", extra_die, how))
    parts += [_part("db", Term(t.sign * db_sign, t.kind, t.count, t.sides, t.value), how) for t in bonus or ()]
    if kind == IMPALE:
        parts += [_part("extra", t, "roll") for t in own]
    return {"kind": kind, "parts": parts, "total": max(0, sum(p["v"] for p in parts)), "db_unknown": bonus is None}


def heavy_hitter_die(weapon: Sequence[Term]) -> Optional[Term]:
    """(Pulp Cthulhu p. 25): one more die of the weapon's own type: the sides of its first die (1D3 unarmed,
    1D6 a sword); None for a formula with no die."""
    first = next((t for t in weapon if t.kind == "dice" and t.sign > 0), None)
    return Term(1, "dice", 1, first.sides) if first is not None else None


def brutal_hit(weapon: Sequence[Term], bonus: Optional[List[Term]], kind: str = NORMAL,
               extra_die: Optional[Term] = None) -> Tuple[dict, dict]:
    """(Pulp Cthulhu p. 78, Insane brutality): the whole hit rolled twice; (the higher, the other). A tie keeps
    the first."""
    a, b = roll_hit(weapon, bonus, kind, extra_die), roll_hit(weapon, bonus, kind, extra_die)
    return (a, b) if a["total"] >= b["total"] else (b, a)


def through(total: int, armour: Optional[int]) -> int:
    return max(0, int(total) - int(armour or 0))


# --- automatic fire -------------------------------------------------------------------------------------------

DIFFS = ("regular", "hard", "extreme", "critical")     # Critical (a natural 01) before impossible (p. 116)


@dataclass(frozen=True)
class Volley:
    number: int
    bullets: int
    bonus_penalty: int
    difficulty: Optional[str]          # None: past Extreme, the volley cannot hit (not rolled)
    target: int = 1


def volley_size(skill_value: int) -> int:
    """The tens digit of the skill, at least 3."""
    return max(3, int(skill_value) // 10)


MIN_VOLLEY = 3                  # Keeper Rulebook pp. 115, 410: the smallest full-automatic volley is 3 bullets
_BURST_EN = re.compile(r"\bbursts?\b", re.IGNORECASE)
# the burst's size wherever it stands beside the word: "burst 3", "burst of 3", "burst (3)",
# "burst fire (3 rounds)", "3-round burst", "3 burst", "(3) burst"; in Chinese "点射3", "点射(3发)", "3发点射", "3点射"
_BURST_UNIT = r"(?:rounds?|rds?|bullets?|shots?)"
_BURST_N = re.compile(r"\bbursts?\b(?:[\s-]*(?:fire|mode|of|only))*[\s-]*[(\[]?\s*(\d+)"
                      rf"(?:[\s-]*{_BURST_UNIT})?(?:\s*(?:only\s*)?[)\]])?"
                      rf"|[(\[]?(\d+)\s*[)\]]?[\s-]*(?:{_BURST_UNIT}[\s-]*)?(?:\)\s*)?bursts?\b", re.IGNORECASE)
_BURST_N_ZH = re.compile(r"[点點]射(?:模式)?(?:限定)?[(\[]?(\d+)[发發轮輪]?[)\]]?"
                         r"|[(\[]?(\d+)[)\]]?[发發轮輪]?[)\]]?的?[点點]射")
_FULL_EN = re.compile(r"(?<![\w-])(?<!semi )(?:full(?:y)?[\s-]*)?auto(?:matic)?\b(?![-\s]?load)", re.IGNORECASE)
_FULL_ZH = re.compile(r"连发|連發|全自[动動]|(?<!半)自[动動](?!装填|裝填)")
_BURST_ZH = re.compile(r"点射|點射")


def auto_modes(skill_key: Optional[str], attacks: Optional[str]) -> Tuple[Tuple[int, ...], bool]:
    """(Keeper Rulebook pp. 115, 410): (the burst sizes a weapon fires, whether it fires full auto) from
    its attacks text. A burst is the number the text gives ("burst 3"); "burst" with no number is 2 or 3 (the book's
    burst, its size unknown: ours). Full auto: the words full auto, auto or automatic (not semi-automatic), or the
    Submachine Gun or Machine Gun skill with neither word (ours). No weapon picked: both (2 or 3, or full auto)."""
    t = _attacks_normal(attacks or "")
    z = re.sub(r"[\s-]+", "", t)
    bursts: Tuple[int, ...] = ()
    if _BURST_EN.search(t) or _BURST_ZH.search(z):
        m = _BURST_N.search(t) or _BURST_N_ZH.search(z)
        bursts = (int(m.group(1) or m.group(2)),) if m else (2, 3)
    full = bool(_FULL_EN.search(t) or _FULL_ZH.search(z))
    if not bursts and not full and skill_key in AUTO_SKILLS:
        full = True
    return bursts, full


def full_auto_split(bullets: int, skill_value: int) -> Optional[List[int]]:
    """The full-auto volleys of the bullets: each up to volley_size and at least MIN_VOLLEY (Keeper
    Rulebook pp. 115, 410). Full volleys first; a last one short of 3 takes bullets from the volleys before it, each
    keeping 3 at least (ours: the book lets a volley be up to its size). None when no such split exists (1 or 2
    bullets; 4 or 5 at volleys of 3)."""
    return _split(int(bullets), volley_size(skill_value))


def _split(bullets: int, size: int) -> Optional[List[int]]:
    n = -(-bullets // size)
    if bullets < MIN_VOLLEY or MIN_VOLLEY * n > bullets:
        return None
    out = [size] * (bullets // size) + ([bullets % size] if bullets % size else [])
    i = len(out) - 2
    while out[-1] < MIN_VOLLEY:
        take = min(out[i] - MIN_VOLLEY, MIN_VOLLEY - out[-1])
        out[i] -= take
        out[-1] += take
        i -= 1
    return out


def _target_splits(bullets: int, size: int, targets: int) -> List[List[int]]:
    """Share aimed rounds as evenly as legal volleys allow. A legal remainder with at least three per
    target can always be divided further, by shrinking volleys down to three as needed."""
    if targets < 1 or size < MIN_VOLLEY or bullets < targets * MIN_VOLLEY:
        raise ValueError("Impossible volley allocation")
    groups = []
    for count in range(targets, 1, -1):
        # At size 4 a five-round share is impossible, for example. Prefer the nearer legal share,
        # giving earlier targets the extra round on a tie. The last gets the whole remainder.
        shares = range(MIN_VOLLEY, bullets - (count - 1) * MIN_VOLLEY + 1)
        for share in sorted(shares, key=lambda n: (abs(n * count - bullets), -n)):
            group = _split(share, size)
            if group and _split(bullets - share, size):
                groups.append(group)
                bullets -= share
                break
        else:
            raise ValueError("Impossible volley allocation")
    last = _split(bullets, size)
    if last is None:
        raise ValueError("Impossible volley allocation")
    return groups + [last]


def auto_fire_mode(bullets: int, skill_value: int, attacks: Optional[str], skill_key: Optional[str],
                   picked: bool = True) -> Optional[str]:
    """"burst" (one volley of a burst size), "full" (full-auto volleys) or None (refused: neither
    fits the bullets asked)."""
    bursts, full = auto_modes(skill_key, attacks) if picked else ((2, 3), True)
    if int(bullets) in bursts:
        return "burst"
    if full and full_auto_split(bullets, skill_value) is not None:
        return "full"
    return None


def nearest_full_auto(bullets: int, skill_value: int, most: int = 100) -> List[int]:
    """The bullet counts nearest below and above that full auto can fire (full_auto_split), for the refusal."""
    below = next((b for b in range(int(bullets) - 1, MIN_VOLLEY - 1, -1) if full_auto_split(b, skill_value)), None)
    above = next((b for b in range(int(bullets) + 1, most + 1) if full_auto_split(b, skill_value)), None)
    return [b for b in (below, above) if b is not None]


def volleys(bullets: int, skill_value: int, bonus_penalty: int = 0, difficulty: str = "regular",
            burst: bool = False, targets: int = 1, size: Optional[int] = None) -> List[Volley]:
    """The volleys of the bullets: a burst (``burst``) is one volley; full auto is full_auto_split
    (each volley 3 up to volley_size; ValueError when the bullets cannot be split so). The first at the dice and
    difficulty asked; each further one a penalty die more; where that would pass two penalty dice the roll keeps two
    and the difficulty goes up a step: Hard, Extreme, then Critical (only a critical hits); past Critical it cannot hit
    (Keeper Rulebook p. 116)."""
    bullets = int(bullets)
    if burst and (targets != 1 or size is not None):
        raise ValueError("A fixed burst is one volley")
    maximum = volley_size(skill_value)
    if size is not None and not MIN_VOLLEY <= size <= maximum:
        raise ValueError("Invalid volley size")
    groups = [[bullets]] if burst else _target_splits(bullets, size or maximum, targets)
    out: List[Volley] = []
    for target, group in enumerate(groups, 1):
        for b in group:
            n = len(out)
            out.append(Volley(n + 1, b, *volley_dice(n, bonus_penalty, difficulty), target))
    return out


def volley_dice(index: int, bonus_penalty: int, difficulty: str = "regular") -> Tuple[int, Optional[str]]:
    """One volley's (dice, difficulty), the first at index 0: the dice asked, with every bonus die already counted in
    (typed, a point-blank band, a talent's or a run's), less one for each volley before it; only what
    is left past two penalty dice raises the difficulty (Keeper Rulebook p. 116: a further roll adds a penalty die or
    takes away a bonus die). None: past Critical, it cannot hit."""
    from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE
    net = min(MAX_BONUS_PENALTY_DICE, int(bonus_penalty) - int(index))
    steps = 0
    if net < -2:
        steps, net = -2 - net, -2
    d = DIFFS.index(difficulty) + steps
    return net, (DIFFS[d] if d < len(DIFFS) else None)


def volley_hits(bullets: int, met: bool, extreme: bool, difficulty: Optional[str], natural: int) -> Tuple[int, int]:
    """(bullets that hit, of them impaling). A success: half (rounded down, at least 1); an Extreme success: all, the
    first half impaling; with the difficulty already Extreme (or Critical) the best is the plain hit, half the volley
    and no impale, a natural 01 too (Keeper Rulebook p. 116). met: the volley's difficulty was reached (at
    Critical, only by a critical)."""
    if not met or difficulty is None:
        return 0, 0
    half = max(1, bullets // 2)
    if extreme and difficulty not in ("extreme", "critical"):
        return bullets, half
    return half, 0


MAX_SHOTS = 10


BARREL_SKILL = "rifle_shotgun"


def _single_attacks(attacks: Optional[str]) -> str:
    """Leave the separate-shot limits intact, removing numbers that size a burst instead."""
    t = _attacks_normal(attacks or "").strip().casefold()
    t = _BURST_N.sub("burst ", t).strip()
    if _BURST_ZH.search(t):
        t = _BURST_N_ZH.sub("点射", re.sub(r"[\s-]+", "", t))
    return t.replace("或", " or ")


def _automatic_only(text: str) -> bool:
    """Match the whole entry so a mixed or semi-automatic mode still allows singles."""
    text = text.strip(" .。")
    en = re.sub(r"^only[ -]+|[ -]+\(?only\)?$", "", text)
    en = re.sub(r"[ -]+(?:fire|firing|mode)$", "", en)
    zh = re.sub(r"[\s-]+", "", text)
    zh = re.sub(r"^(?:[仅僅只](?:限|能|可|有|支持)?|限)(?:使用|用|支持)?", "", zh)
    zh = re.sub(r"(?:射[击擊]|[扫掃]射|(?<=[动動])[连連][发發])?(?:模式)?(?:限定|[仅僅]限)?$", "", zh)
    return (all(_FULL_EN.fullmatch(m) or _BURST_EN.fullmatch(m) for m in re.split(r"\s*(?:/|\bor\b)\s*", en))
            or all(_FULL_ZH.fullmatch(m) or _BURST_ZH.fullmatch(m) for m in re.split(r"/|or", zh)))


def max_shots(attacks: Optional[str], skill_key: Optional[str] = None) -> Tuple[int, bool]:
    """(Keeper Rulebook pp. 113-114, 405; Pulp Cthulhu p. 261; docs/ROLLS.md "Several shots in a round"):
    (the most shots a weapon fires in a round, whether each takes a penalty die when more than one is fired) from its
    attacks text. A bracketed maximum adds a penalty die to each shot. A plain rate adds none by itself
    (Shuriken, K401, P257). Handguns and automatic weapons firing single shots have their own penalty
    (K113-114). The shotgun target choice overrides either rate. Burst or full auto alone allows no singles.
    "1 or 2"
    is two barrels only on a Rifle/Shotgun weapon (skill_key: the book's double-barrelled guns, its shotguns and its
    elephant gun, are all of that skill); on any other weapon it is read as "1 (2)", each shot with a penalty die
    (ours: Keeper Rulebook p. 113's rule for several single shots)."""
    t = _single_attacks(attacks)
    if _automatic_only(t):
        return 0, False
    m = re.search(r"\(\s*(\d+)\s*\)", t)
    if m:
        return max(1, min(MAX_SHOTS, int(m.group(1)))), True
    m = re.search(r"(?<![\d/])(\d+)\s*or\s*(\d+)(?![\d/])", t)
    if m:
        return max(1, min(MAX_SHOTS, max(int(m.group(1)), int(m.group(2))))), skill_key != BARREL_SKILL
    m = re.fullmatch(r"\s*(\d+)\s*", t)
    if m:
        return max(1, min(MAX_SHOTS, int(m.group(1)))), skill_key == "handgun" or skill_key in AUTO_SKILLS
    return 1, False


def barrels(attacks: Optional[str], skill_key: Optional[str] = None) -> bool:
    """The attacks value is "1 or 2" (two barrels: Keeper Rulebook p. 405, Pulp Cthulhu p. 261); on a
    Rifle/Shotgun weapon only (max_shots)."""
    if skill_key != BARREL_SKILL:
        return False
    t = _single_attacks(attacks)
    return re.search(r"(?<![\d/])(\d+)\s*or\s*(\d+)(?![\d/])", t) is not None and "(" not in t


def shotgun(skill_key: Optional[str], attacks: Optional[str], damage: Optional[str], name: Optional[str] = None) -> bool:
    """(Keeper Rulebook p. 405, Pulp Cthulhu p. 261: a shotgun's two shots at one target take no
    penalty die, the second at another target takes one): a Rifle/Shotgun weapon whose damage changes with range (the
    shotguns' "4D6/2D6/1D6", the sawed-off's two bands) or that has two barrels ("1 or 2"; ours: the elephant gun's
    two barrels are read the same way, the books leaving them unsettled). Or one whose name says it is
    a shotgun or fires slugs (data/combat_weapons.json's "shotgun" and "slug" entries: a shotgun loaded with slugs is
    still a shotgun, whatever its damage)."""
    if skill_key != BARREL_SKILL:
        return False
    alts = parse_formula(damage or "")
    row = weapon_default(name) if name else None
    named = row is not None and row.get("match") in ("shotgun", "slug")
    return named or barrels(attacks, skill_key) or (alts is not None and len(alts) > 1)


def talent_off(conn: sqlite3.Connection, inv, ruleset: Optional[str], key: str,
               when: Optional[str] = None) -> Optional[str]:
    """Why a talent the hero holds does not act on this combat roll: "rules" (the roll's rules are not Pulp),
    "suspended" (Amnesia suspends the hero's pulp talents: cocbot.pulp.amnesia; at 'when', a roll's time, else now);
    None when it acts, or when the hero does not hold it (nothing to say). The one question the several-shots and the
    damage code ask, as every other talent use does."""
    if inv is None or key not in tuple(getattr(inv, "talents", None) or ()):
        return None
    if ruleset != "pulp":
        return "rules"
    from cocbot.pulp import amnesia
    if amnesia.is_pulp_talent(key):
        held = amnesia.held_at(conn, inv.id, when) if when else amnesia.held(conn, inv.id)
        if held is not None:
            return "suspended"
    return None


def plain_ammo(ammo: Optional[str]) -> Optional[int]:
    s = (ammo or "").strip()
    return int(s) if s.isdigit() else None


def malfunctioned(natural: int, malfunction: Optional[int]) -> bool:
    """A roll at or above the weapon's malfunction number from the sheet (Keeper Rulebook p. 118); a weapon
    with none never malfunctions (a fumble is a fumble: the Keeper says what goes wrong)."""
    return malfunction is not None and int(natural) >= int(malfunction)


def jammed(fam: Optional[str], natural: int, level, malfunction: Optional[int]) -> bool:
    """A roll at or above the weapon's malfunction number is its malfunction; on a weapon that is not a
    firearm or a bow (a chainsaw, a thrown device) a roll that is also a fumble stays the fumble (the chainsaw's
    doubled range included: ours, its fumble is the worse outcome); a firearm's stays the malfunction, as before (the
    Keeper may choose otherwise, Keeper Rulebook p. 118)."""
    if not malfunctioned(natural, malfunction):
        return False
    return fam in (FIREARM, BOW) or level != SuccessLevel.FUMBLE


def _shot_of(conn: sqlite3.Connection, roll_id: int):
    """((weapon name, detail), the shot's row) when this roll is one of several shots in a round, else None."""
    r = conn.execute("SELECT weapon_name, detail_json FROM combat_damage WHERE request_key LIKE 'shots:%' AND roll_id<=? "
                     "ORDER BY roll_id DESC LIMIT 1", (int(roll_id),)).fetchone()
    if not r:
        return None
    d = json.loads(r[1] or "{}")
    v = next((v for v in d.get("volleys") or () if v.get("roll_id") == int(roll_id)), None)
    return ((r[0], d), v) if v is not None else None


HH_KEY = "heavy_hitter"


def side_wins(conn: sqlite3.Connection, roll) -> bool:
    from cocbot.rolls.opposed import answered
    from cocbot.rolls.service import RollService
    out = answered(RollService(conn), roll.opposed_of)
    return out is not None and out.winner is not None and out.winner.id == roll.id


HH_BACK_KEY = "hh_back:{}"           # the request id of a payment's give-back (once: pulp_events.request_id)


def hh_paid_rolls(conn: sqlite3.Connection, investigator_id: int) -> dict:
    """{attack roll id: pulp_events id} of the hero's Heavy Hitter payments tied to an attack; a payment
    given back (give_back_heavy_hitter) no longer counts."""
    rows = [(int(event_id), json.loads(detail or "{}")) for event_id, detail in conn.execute(
            "SELECT event_id, detail_json FROM pulp_events WHERE kind='talent_spend' AND investigator_id=? "
            "ORDER BY event_id", (int(investigator_id),))]
    back = {int(d["hh_back_of"]) for _, d in rows if d.get("hh_back_of") is not None}
    out = {}
    for event_id, d in rows:        # a payment given back does not hide a later one for the roll
        if d.get("talent_key") == HH_KEY and d.get("talent_roll") is not None and event_id not in back:
            out.setdefault(int(d["talent_roll"]), event_id)
    return out


def give_back_heavy_hitter(conn: sqlite3.Connection, roll_ids, actor: object, why: str) -> list:
    """(Pulp Cthulhu p. 25): after a tie broken with Luck or a Keeper's swap of the attacker (why: "tie" or
    "swap"), a side of the opposed roll whose Heavy Hitter payment went to its hit, which no longer wins and whose
    damage was not rolled, gets the Luck back: a pulp_events talent_spend row the other way (detail hh_back_of: the
    payment; request id HH_BACK_KEY, so once) and, in a campaign, the Luck line "pulp_hh_back" in its history. Runs
    inside the caller's transaction; a give-back that cannot be written (the hero no longer an active participant, its
    Luck changed under it) leaves the rest standing and is reported. Returns [{"name", "cost", "before", "after"} or
    {"name", "cost", "failed": True}]."""
    from cocbot.pulp.roll_talents import chain
    from cocbot.rolls.service import RollService
    svc = RollService(conn)
    out = []
    for rid in roll_ids:
        roll = svc._get(int(rid))
        if roll is None or roll.investigator_id is None or roll.opposed_of is None or side_wins(conn, roll):
            continue
        links = chain(conn, roll.id)
        paid = hh_paid_rolls(conn, roll.investigator_id)
        event = next((paid[r] for r in links if r in paid), None)
        if event is None or any(conn.execute("SELECT 1 FROM combat_damage WHERE roll_id=? AND request_key LIKE 'dmg:%'",
                                             (int(r),)).fetchone() for r in links):
            continue
        row = conn.execute("SELECT campaign_id, luck_before, luck_after FROM pulp_events WHERE event_id=?",
                           (int(event),)).fetchone()
        inv = conn.execute("SELECT name, luck FROM investigators WHERE investigator_id=?",
                           (int(roll.investigator_id),)).fetchone()
        cost = max(0, int(row[1] or 0) - int(row[2] or 0)) if row else 0
        if not cost or inv is None or inv[1] is None:
            continue
        before = int(inv[1])
        after = min(99, before + cost)
        conn.execute("SAVEPOINT hh_back")
        try:
            cur = conn.execute(
                "INSERT OR IGNORE INTO pulp_events (user_id, investigator_id, campaign_id, kind, luck_before, luck_after, "
                "detail_json, request_id) VALUES (?, ?, ?, 'talent_spend', ?, ?, ?, ?)",
                (str(actor), int(roll.investigator_id), row[0], before, after,
                 json.dumps({"talent_key": HH_KEY, "hh_back_of": int(event), "hh_back_why": why,
                             "hh_back_roll": int(roll.id)}, sort_keys=True), HH_BACK_KEY.format(int(event))))
            if not cur.rowcount:                         # given back already
                conn.execute("RELEASE SAVEPOINT hh_back")
                continue
            back_id = int(cur.lastrowid)
            if row[0] is not None:
                from cocbot.campaigns.service import CampaignService
                CampaignService(conn).pulp_change_in_tx(actor, int(row[0]), int(roll.investigator_id), "hh_back",
                                                        before, after, pulp_event_id=back_id)
            else:
                from cocbot.characters.service import touch
                touch(conn, int(roll.investigator_id), None)
                if conn.execute("UPDATE investigators SET luck=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                                "WHERE investigator_id=? AND luck=?",
                                (after, int(roll.investigator_id), before)).rowcount != 1:
                    raise ValueError("luck changed")
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT hh_back")
            conn.execute("RELEASE SAVEPOINT hh_back")
            out.append({"name": inv[0], "cost": cost, "failed": True})
            continue
        conn.execute("RELEASE SAVEPOINT hh_back")
        out.append({"name": inv[0], "cost": cost, "before": before, "after": after})
    return out


def damage_pick(conn, roll):
    """Return the chosen weapon for a hit eligible for Roll damage and Heavy Hitter."""
    from cocbot.combat_pick import of_roll
    from cocbot.combat_luck import set_of
    if roll.replaced_by or not outcome(roll).passed:
        return None
    if roll.opposed_of is not None:
        if not side_wins(conn, roll):
            return None
    elif set_of(conn, roll.id) is not None:
        return None
    pick = of_roll(conn, roll.id)
    return pick if pick and pick.armed else None


def heavy_hitter_target(conn: sqlite3.Connection, inv, campaign_id: Optional[int], user_id: object):
    """The attack (Pulp Cthulhu p. 25) a Heavy Hitter payment goes to: the roller's newest combat roll with this
    hero in the Luck window (in its campaign, or none), which must be a melee hit (the winning side of an opposed
    attack counts) whose damage is not rolled yet and not paid for already, the talent acting on it. Paying before the
    attack is refused (ours: the book ties the die to dealing the damage, so the bot ties it to a hit). Returns the
    roll; raises InvalidState with the reason, before any Luck is taken."""
    from cocbot.characters.service import InvalidState
    from cocbot.pulp.roll_talents import chain
    from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
    from cocbot.rolls.service import RollService
    svc = RollService(conn)
    rows = conn.execute(
        "SELECT roll_id FROM rolls WHERE investigator_id=? AND campaign_id IS ? AND user_id=? AND subject_kind='skill' "
        f"AND utc_epoch(created_at) >= utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now','-{LUCK_WINDOW_SECONDS // 60} minutes')) "
        "ORDER BY roll_id DESC", (int(inv.id), campaign_id, str(user_id))).fetchall()
    paid = hh_paid_rolls(conn, inv.id)
    for (rid,) in rows:
        roll = svc._get(int(rid))
        if roll is None or roll.replaced_by is not None:
            continue
        fam = family(conn, roll.subject_key)
        if fam is None:
            continue
        args = dict(id=roll.id, subject=roll.subject_label, natural=f"{roll.natural:02d}")
        if fam != MELEE:
            raise InvalidState(Msg("fx13c_hh_not_melee", **args))
        if damage_pick(conn, roll) is None:
            raise InvalidState(Msg("fx13c_hh_missed", **args))
        if conn.execute("SELECT 1 FROM combat_damage WHERE roll_id=? AND request_key LIKE 'dmg:%'",
                        (int(roll.id),)).fetchone():
            raise InvalidState(Msg("fx13c_hh_after_damage", **args))
        if any(r in paid for r in chain(conn, roll.id)):
            raise InvalidState(Msg("fx13c_hh_paid", **args))
        why = talent_off(conn, inv, roll.rules.ruleset, HH_KEY, roll.created_at)
        if why is not None:
            raise InvalidState(Msg("fx13c_hh_off_at_roll", **args, why=Msg(f"fx13c_off_{why}")))
        return roll
    raise InvalidState(Msg("fx13c_hh_no_hit"))


# --- an opposed roll that is an attack (Keeper Rulebook pp. 103, 106) ------------------------------------

def _side_kind(conn: sqlite3.Connection, roll) -> str:
    """"fight" (a Fighting skill), "dodge", "number" (a typed value: a non-player character) or "other"."""
    if roll.subject_kind == "numeric":
        return "number"
    if roll.subject_kind != "skill":
        return "other"
    if roll.subject_key == "dodge":
        return "dodge"
    fam = family(conn, roll.subject_key)
    if fam in (FIREARM, BOW):
        return "shot"                                    # a firearm or bow attack is not opposed (K p. 113)
    if fam == THROWN:
        return "throw"                                   # dodged as a Fighting attack (K p. 108)
    return "fight" if fam == MELEE else "other"


def attack_case(conn: sqlite3.Connection, first, second):
    """(case, the attacking side's roll) when an opposed roll is an attack, read from the skills rolled; (None, None)
    for an ordinary opposed roll. A Fighting skill against Dodge: "dodge", the Fighting side attacks. A typed value
    against Dodge: "dodge", the value attacks. Fighting against Fighting: "fight_back", the side that started the
    roll attacks (ours). A typed value that started, answered with Fighting: "fight_back", the value attacks. Fighting or Throw
    that started, answered with a typed value: the bot cannot tell whether the non-player character dodged or fought
    back: the Keeper's stored answer (set_defence), else "ask"."""
    a, b = _side_kind(conn, first), _side_kind(conn, second)
    pair = {a, b}
    if "shot" in pair:              # a firearm (or a bow, treated like one: K p. 108) is never opposed
        return "firearm", (first if a == "shot" else second)
    if pair == {"fight", "dodge"} or pair == {"throw", "dodge"}:   # a thrown attack dodged as Fighting is
        return "dodge", (first if a in ("fight", "throw") else second)
    if pair == {"number", "dodge"}:
        return "dodge", (first if a == "number" else second)
    if a == "fight" and b == "fight":
        return "fight_back", (second if attacker_swapped(conn, first.id) else first)     # the Keeper's swap
    if a == "number" and b == "fight":
        return "fight_back", first
    if a in ("fight", "throw") and b == "number":
        if a == "fight" and attacker_swapped(conn, first.id):
            return "fight_back", second
        chosen = defence_of(conn, first.id)
        return (chosen or "ask"), first
    return None, None


def assumed_attacker(conn: sqlite3.Connection, first, second) -> Optional[str]:
    """For an attack whose attacker the bot took without being told: "started" (Fighting against Fighting, or a
    Fighting skill answered with a typed value and no defence chosen: the side that started attacks), "swapped" (a
    Keeper said the other side attacked), else None."""
    a, b = _side_kind(conn, first), _side_kind(conn, second)
    if a != "fight" or b not in ("fight", "number"):
        return None
    if attacker_swapped(conn, first.id):
        return "swapped"
    if b == "number" and defence_of(conn, first.id) is not None:
        return None
    return "started"


SIDE_KEY = "side:{}"        # a combat_damage row with no damage: a Keeper's "the other side attacked", once


def attacker_swapped(conn: sqlite3.Connection, first_roll_id: int) -> bool:
    return conn.execute("SELECT 1 FROM combat_damage WHERE request_key=?",
                        (SIDE_KEY.format(int(first_roll_id)),)).fetchone() is not None


def swap_attacker(conn: sqlite3.Connection, first_roll_id: int, actor: object) -> bool:
    """The other side of this opposed roll attacked; stored once (no migration: a combat_damage row keyed
    "side:<first roll>", which no damage reader matches). Whether it was stored now."""
    cur = conn.execute("INSERT OR IGNORE INTO combat_damage (request_key, roll_id, user_id, weapon_name, detail_json) "
                       "VALUES (?, NULL, ?, '', ?)", (SIDE_KEY.format(int(first_roll_id)), str(actor),
                                                   json.dumps({"swapped": True})))
    return bool(cur.rowcount)


def defence_of(conn: sqlite3.Connection, first_roll_id: int) -> Optional[str]:
    r = conn.execute("SELECT defence FROM combat_defence WHERE first_roll_id=?", (int(first_roll_id),)).fetchone()
    return r[0] if r else None


def set_defence(conn: sqlite3.Connection, first_roll_id: int, defence: str, actor: object) -> bool:
    """The Keeper's answer for an attack against a typed value, once (a second answer keeps the first). Whether it was
    stored now."""
    cur = conn.execute("INSERT OR IGNORE INTO combat_defence (first_roll_id, defence, chosen_by) VALUES (?, ?, ?)",
                       (int(first_roll_id), defence, str(actor)))
    conn.commit()
    return bool(cur.rowcount)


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
    """Damage was rolled from this result: a damage row for the roll whose formula the bot could read (a formula
    it cannot read rolls nothing: the player rolls by hand, so the roll can still change)."""
    rows = conn.execute("SELECT detail_json FROM combat_damage WHERE roll_id=? AND request_key LIKE 'dmg:%'",
                        (int(roll_id),)).fetchall()
    return any(not json.loads(r[0] or "{}").get("unreadable") for r in rows)


def _volley_of(conn: sqlite3.Connection, roll_id: int) -> Optional[dict]:
    """The volley row (detail "volleys") of the automatic fire this roll was rolled for, else None."""
    r = conn.execute("SELECT detail_json FROM combat_damage WHERE request_key LIKE 'auto:%' AND roll_id<=? "
                     "ORDER BY roll_id DESC LIMIT 1", (int(roll_id),)).fetchone()
    if not r:
        return None
    return next((v for v in json.loads(r[0] or "{}").get("volleys") or () if v.get("roll_id") == int(roll_id)), None)


def before_picks(conn: sqlite3.Connection, roll) -> bool:
    """A weapon-skill roll by an investigator with no weapon stored that was made before weapons were
    picked at the roll (its chain's first roll is older than migration 130): no damage or Luck follows from it; it is
    rolled again with /check (the bot's reading)."""
    if roll is None or roll.subject_kind != "skill" or roll.investigator_id is None or family(conn, roll.subject_key) is None:
        return False
    from cocbot.combat_pick import of_roll
    if of_roll(conn, roll.id) is not None:
        return False
    from cocbot.pulp.roll_talents import chain
    first = conn.execute("SELECT created_at FROM rolls WHERE roll_id=?", (chain(conn, int(roll.id))[0],)).fetchone()
    mig = conn.execute("SELECT applied_at FROM schema_migrations WHERE version=130").fetchone()
    return first is not None and mig is not None and str(first[0]) < str(mig[0])


def luck_refusal(conn: sqlite3.Connection, roll_id: int) -> Optional[str]:
    """Why Luck cannot change this roll (a message code; None: nothing here stops it): a firearm's malfunction
    (Keeper Rulebook p. 99), its damage was already rolled from this result (on an opposed roll,
    from either side's), or a roll of a set of shots or volleys that no longer takes it (cocbot.combat_luck.refusal)."""
    from cocbot.rolls.service import RollService
    roll = RollService(conn)._get(int(roll_id))
    if roll and outcome(roll).malfunction:
        return "sw_c_luck_malf"
    if before_picks(conn, roll):
        return "fx15w_old_roll"
    sides = [int(roll_id)] if roll is None or roll.opposed_of is None else [int(r[0]) for r in conn.execute(
        "SELECT roll_id FROM rolls WHERE opposed_of=?", (int(roll.opposed_of),))]
    if any(damage_rolled(conn, rid) for rid in sides):
        return "cb_luck_after_damage"
    from cocbot.combat_luck import refusal
    return refusal(conn, roll_id)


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
    ignored: Tuple[int, ...] = ()      # rolls of a set whose jam or fumble was ignored with Luck (read)
    triggers: Tuple[str, ...] = ()
    zero_shares: dict = field(default_factory=dict)

    @property
    def hits(self) -> List[dict]:
        return list(self.detail.get("hits") or [])

    def hit_roll(self, n: int) -> Optional[int]:
        """Roll number to add to a receipt. A typed NPC attack already names its roll."""
        if self.detail.get("typed_attack"):
            return None
        if self.detail.get("blast_yards"):
            return self.roll_id  # A blast indexes shares by target, all from the same roll.
        hit = self.hits[n - 1]
        number = hit.get("shot") or hit.get("volley")
        return next((v["roll_id"] for v in self.detail.get("volleys") or ()
                     if v.get("n") == number and v.get("roll_id")), self.roll_id)


_DCOLS = ("damage_id, request_key, roll_id, user_id, campaign_id, investigator_id, weapon_name, detail_json, armour, "
          "applied_to, applied_by")


def _damage(r) -> Damage:
    return Damage(int(r[0]), r[1], r[2], str(r[3]), r[4], r[5], r[6], json.loads(r[7] or "{}"), r[8], r[9], r[10])


def _ignored(conn: sqlite3.Connection, d: Optional[Damage]) -> Optional[Damage]:
    """(Pulp Cthulhu p. 61): the rolls of a set of shots or volleys whose fumble or jam was ignored
    with Luck (the spend's request id, apps.discord_bot.play.combat.fumbles.fumble_key), read as they stand."""
    if d and d.detail.get("blast_yards"):
        receipts = {v[0]: k for k, v in d.detail.get("tough", {}).items() if v[0] is not None}
        if receipts:
            rows = conn.execute(f"SELECT event_id, old_value FROM campaign_events WHERE kind='{ek.HP_HIT}' AND field='hp' "
                                "AND old_value IN ('ignore','kill') "
                                f"AND event_id IN ({','.join('?' for _ in receipts)})", tuple(receipts))
            d.zero_shares = {receipts[event]: answer for event, answer in rows}
    if d is None or not (d.detail.get("shots") or d.detail.get("auto")):
        return d
    from cocbot.campaigns.sanity_bouts import triggers
    d.triggers = triggers(conn, d.campaign_id, d.investigator_id, fighting=True)
    keys = [f"nb_fumble:{int(v['roll_id'])}" for v in d.detail.get("volleys") or () if v.get("roll_id") is not None]
    if keys:
        rows = conn.execute(f"SELECT request_id FROM pulp_events WHERE request_id IN ({','.join('?' * len(keys))})",
                            keys).fetchall()
        d.ignored = tuple(int(str(r[0]).split(":")[1]) for r in rows)
    return d


def standing_damage(conn, d: Damage):
    """Read current claims without changing the dice or freeing hits in storage.
    A receipt names the HP event for a hit (for blasts, a target). Legacy
    claims without events stand. Both barrels have to come free together.
    """
    from cocbot.pulp.tough_guy import _standing
    tough = dict(d.detail.get("tough") or {})
    lines = {n: v for n, v in tough.items() if v[0] is not None}
    gone = {n for n, v in lines.items() if not _standing(conn, v[0])}
    if not gone or d.detail.get("barrels") and len(gone) != len(lines):
        return d, {}

    def name(iid):
        row = conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (iid,)).fetchone()
        return row[0] if row else f"#{iid}"

    reverted = {event: name(iid) for n, (event, _, _, iid, *_) in lines.items() if n in gone}
    applied = dict(d.detail.get("applied_hits") or {})
    if d.detail.get("barrels"):
        gone = set(tough)
        applied.clear()
    elif d.applied_to is not None:
        # A whole volley may now have just some of its hits standing.
        who = [d.applied_to, name(d.applied_to), d.armour]
        for n in range(1, len(d.hits) + 1):
            applied.setdefault(str(n), who)
    for n in gone:
        applied.pop(n, None)
        tough.pop(n, None)
    detail = dict(d.detail, tough=tough)
    if applied:
        detail["applied_hits"] = applied
    else:
        detail.pop("applied_hits", None)
    return replace(d, applied_to=None, applied_by=None, detail=detail), reverted


def damage_complete(conn, d: Damage) -> bool:
    if d.applied_to is not None:
        return True
    if not d.detail.get("blast_yards"):
        return False
    people = conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? "
                          "AND status='active'", (d.campaign_id,))
    return all(str(p[0]) in d.detail.get("applied_hits", {}) for p in people)


def damage_by_key(conn: sqlite3.Connection, key: str) -> Optional[Damage]:
    r = conn.execute(f"SELECT {_DCOLS} FROM combat_damage WHERE request_key=?", (key,)).fetchone()
    return _ignored(conn, _damage(r)) if r else None


def damage_by_id(conn: sqlite3.Connection, damage_id: int) -> Optional[Damage]:
    r = conn.execute(f"SELECT {_DCOLS} FROM combat_damage WHERE damage_id=?", (int(damage_id),)).fetchone()
    return _ignored(conn, _damage(r)) if r else None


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
           "brutal_hit", "formula_extras", "heavy_hitter_die", "max_shots", "barrels", "shotgun", "talent_off",
           "band_formula", "bonus_for", "claim_apply", "clean_armour", "damage_by_id", "damage_by_key", "db_share",
           "before_picks", "damage_rolled", "damage_pick", "side_wins", "db_terms", "family", "formula_text", "impales", "luck_refusal", "malfunctioned", "jammed", "spreading_shot", "parse_formula",
           "assumed_attacker", "attacker_swapped", "swap_attacker",
           "plain_ammo", "range_of", "ranged", "record_range", "roll_hit", "set_armour", "store_damage", "through", "volley_hits",
           "volley_size", "volleys", "auto_modes", "full_auto_split", "auto_fire_mode", "nearest_full_auto"]
