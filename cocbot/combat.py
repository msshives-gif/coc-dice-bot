"""Weapon families, defaults, range, fumbles, formula parsing and stored damage.

See combat_hits for rolling one hit, combat_fire for volleys and shot limits,
and combat_attacks for opposed attacks and Heavy Hitter payments."""
from __future__ import annotations

from contextlib import nullcontext

import json
import re
import sqlite3
from dataclasses import dataclass, field, replace
from typing import List, Optional, Tuple

from cocbot import event_kinds as ek
from engine.table import shown_ids
from engine.storage.one_tx import one_tx
from engine.config import private_path, settings
from cocbot.rolls.outcome import outcome
from engine.rolling import dice
from cocbot.mechanics.checks import SuccessLevel
from engine.text.i18n import Msg
from engine.errors import InvalidState

MELEE, FIREARM, THROWN, BOW = "melee", "firearm", "thrown", "bow"
RANGED = (FIREARM, THROWN, BOW)
BANDS = ("normal", "long", "very_long", "point_blank")
UNARMED = "1D3+DB"
MAX_ARMOUR = 99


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


def _plural_forms(word: str) -> Tuple[str, ...]:
    """The plain English plurals of a name word: +s, +es, and f / fe to ves (knife, knives)."""
    out = [word + "s", word + "es"]
    if word.endswith("fe"):
        out.append(word[:-2] + "ves")
    elif word.endswith("f"):
        out.append(word[:-1] + "ves")
    return tuple(out)


# --- what the weapons tables say of a weapon by its name (data/combat_weapons.json) ---------------------

_WEAPONS_FILE = private_path(settings.DATA_DIR / "combat_weapons.json")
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


# --- hit types and armour ------------------------------------------------------------------------------------------

NORMAL, MAXIMUM, IMPALE = "normal", "max", "impale"


def through(total: int, armour: Optional[int]) -> int:
    return max(0, int(total) - int(armour or 0))


BARREL_SKILL = "rifle_shotgun"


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


# --- stored rows ----------------------------------------------------------------------------------------------

def record_range(conn: sqlite3.Connection, roll_id: int, band: str) -> None:
    with one_tx(conn):
        conn.execute("INSERT OR IGNORE INTO combat_ranges (roll_id, band) VALUES (?, ?)", (int(roll_id), band))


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
    mig = conn.execute("SELECT started_at FROM weapon_pick_cutoff").fetchone()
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

    def references(self, conn):
        """Resolve the rolls on the whole post, including its run and receipts."""
        run = self.detail.get("run") or {}
        ids = [self.roll_id, self.detail.get("ammo_roll"), run.get("first"), run.get("waiting"),
               (run.get("end") or {}).get("roll_id")]
        ids.extend(v.get("roll_id") for v in self.detail.get("volleys") or ())
        return shown_ids.shown_many(conn, (key for key in ids if key is not None))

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
    return not remaining_blast(conn, d)


def remaining_blast(conn, d):
    """A blast's hits are numbered by participant, not by shot."""
    people = conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? "
                          "AND status='active' ORDER BY investigator_id", (d.campaign_id,))
    return [iid for iid, in people if str(iid) not in d.detail.get("applied_hits", {})]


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
    with one_tx(conn) if commit else nullcontext():
        cur = conn.execute("INSERT OR IGNORE INTO combat_damage (request_key, roll_id, user_id, campaign_id, "
                           "investigator_id, weapon_name, detail_json) VALUES (?,?,?,?,?,?,?)",
                           (key, roll_id, str(user_id), campaign_id, investigator_id, weapon_name,
                            json.dumps(detail, ensure_ascii=False, sort_keys=True)))
        new = bool(cur.rowcount)
    return damage_by_key(conn, key), new  # type: ignore[return-value]


def set_armour(conn: sqlite3.Connection, damage_id: int, armour: Optional[int], actor: object) -> None:
    with one_tx(conn):
        changed = conn.execute("UPDATE combat_damage SET armour=?, armour_by=? WHERE damage_id=?",
                               (armour, str(actor), int(damage_id)))
        if changed.rowcount != 1:
            raise InvalidState(Msg("pts_cancelled"))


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


__all__ = [
    "BANDS", "Damage", "IMPALE", "MAXIMUM", "NORMAL", "formula_extras", "talent_off", "claim_apply",
    "clean_armour", "damage_by_id", "damage_by_key", "before_picks", "damage_rolled", "db_terms", "family",
    "luck_refusal", "malfunctioned", "jammed", "spreading_shot", "parse_formula", "plain_ammo", "range_of",
    "ranged", "record_range", "set_armour", "store_damage", "through",
]
