"""Choose impalement and damage bonus, select a range formula and roll one hit."""
from __future__ import annotations

import re
from typing import List, Optional, Sequence, Tuple

from cocbot.mechanics import dice
from cocbot.combat import (
    BOW, FIREARM, IMPALE, MELEE, NORMAL, THROWN, Term, _plural_forms, db_terms, parse_formula, weapon_default,
)

NO_IMPALE_SKILLS = ("flamethrower", "heavy_weapon")      # burns and blasts (ours)
IMPALE_SKILLS = ("sword", "spear", "axe")                # Fighting skills whose weapons are edged or pointed (ours)

# words in a weapon's name that mean it impales by default (the player can say otherwise on the weapon's form)
IMPALE_WORDS = ("knife", "dagger", "sword", "sabre", "saber", "rapier", "spear", "axe", "hatchet", "arrow", "bolt",
                "bayonet", "blade", "machete", "stiletto", "pike", "lance", "javelin", "harpoon", "trident",
                "cleaver", "katana", "dart", "razor", "sickle", "scythe",
                "刀", "剑", "矛", "斧", "箭", "匕首", "刺刀", "戟")


def db_share(fam: Optional[str]) -> str:
    """How much of the damage bonus a hit adds: full (melee), half (thrown, bow) or none (firearms)."""
    return {MELEE: "full", THROWN: "half", BOW: "half"}.get(fam or "", "none")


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
