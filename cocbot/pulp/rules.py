"""Pulp Cthulhu table rules as pure functions (no database, no Discord).

Each function cites its item in docs/PULP.md. Dice come from an ``rng`` with
``randint(a, b)`` (random.Random, or tests.helpers.SeqRandom), rolled in the
order the docstring states so a test can queue them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from cocbot.i18n import Msg
from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE
from cocbot.pulp import data

LUCK_MAX = 99                     # 2.9: Luck never exceeds 99

# Fixed Luck costs (2.2-2.4)
SCRATCH_COST = 20                 # 2.2 It's Only a Scratch: 20 Luck for 1D6 hit points
AVOID_DEATH_MIN = 30              # 2.3 Avoiding Certain Death: all Luck, at least 30
AVOID_DEATH_HEAL_BONUS = 1        # 2.3 regain 1D6+1 hit points
FUMBLE_COST = 10                  # 2.4 ignore a fumble/malfunction (campaign rule may make it 25 or off)

# 2.15 healing
NATURAL_PER_DAY = 2
HEAL_KINDS = ("first_aid", "medicine", "natural")

WOUND_OUTCOMES = ("dead", "dying", "unconscious", "con_roll", "hurt")


def _die(rng, sides: int) -> int:
    return int(rng.randint(1, sides))


# --- 2.9 Luck recovery --------------------------------------------------------------------------

@dataclass(frozen=True)
class LuckRecovery:
    luck_before: int
    roll: int                     # the 1D100
    beat_luck: bool               # roll higher than current Luck: 2D10+10, else 1D10+5
    dice: Tuple[int, ...]         # the D10s of the gain, in the order rolled
    lucky_die: Optional[int]      # the Lucky talent's extra 1D10, if any
    gain: int                     # points rolled (before the 99 limit)
    luck_after: int               # min(99, before + gain)

    @property
    def applied(self) -> int:
        return self.luck_after - self.luck_before


def luck_recovery(luck: int, rng, lucky: bool = False) -> LuckRecovery:
    """docs/PULP.md 2.9: roll 1D100; higher than current Luck gains 2D10+10, otherwise 1D10+5.
    The Lucky talent adds its die (talents.json lucky, luck_recovery_bonus: 1D10). Luck is capped at 99.

    Dice order: the D100, then the gain's D10s, then Lucky's die.
    """
    roll = int(rng.randint(1, 100))
    beat = roll > int(luck)
    dice = (_die(rng, 10), _die(rng, 10)) if beat else (_die(rng, 10),)
    gain = sum(dice) + (10 if beat else 5)
    lucky_die = _die(rng, lucky_die_sides()) if lucky else None
    gain += lucky_die or 0
    return LuckRecovery(int(luck), roll, beat, dice, lucky_die, gain, min(LUCK_MAX, int(luck) + gain))


def luck_recovery_7e(luck: int, rng) -> LuckRecovery:
    """Standard 7e (Keeper Rulebook p. 99, with the optional rule for spending Luck): after a session roll
    1D100 as for an improvement check; above current Luck gains 1D10, otherwise nothing. Luck is capped at 99.
    No talent adds to it (lane Lk, our reading: the campaign's 7e rule decides, a Pulp hero's Lucky included).

    Dice order: the D100, then the D10 when it beat Luck.
    """
    roll = int(rng.randint(1, 100))
    beat = roll > int(luck)
    dice = (_die(rng, 10),) if beat else ()
    gain = sum(dice)
    return LuckRecovery(int(luck), roll, beat, dice, None, gain, min(LUCK_MAX, int(luck) + gain))


def _talent_effect(talent_key: str, name: str):
    """A value the code uses from a talent's data/pulp effects (the one source, T1)."""
    t = data.talent(talent_key)
    if t is None or name not in t.effects:
        raise ValueError(f"talents.json: {talent_key} has no effect {name!r}")
    return t.effects[name]


def quick_healer_per_day() -> int:
    """2.15: a day of natural healing with Quick Healer (talents.json quick_healer, healing_per_day)."""
    return int(_talent_effect("quick_healer", "healing_per_day"))


def lucky_die_sides() -> int:
    """2.9: the sides of Lucky's extra die (talents.json lucky, luck_recovery_bonus "1D10")."""
    m = re.fullmatch(r"1D(\d+)", str(_talent_effect("lucky", "luck_recovery_bonus")))
    if m is None:
        raise ValueError("talents.json: lucky luck_recovery_bonus is not 1Dn")
    return int(m.group(1))


# --- 2.5 Sanity loss ----------------------------------------------------------------------------

def halve_sanity_loss(loss: int) -> Tuple[int, int]:
    """docs/PULP.md 2.5: halving a Sanity loss costs Luck equal to twice the loss.

    Returns (luck_cost, new_loss). Assumption: the book only shows even losses; an odd loss
    is halved rounding down (the player's favour), e.g. 7 costs 14 and becomes 3.
    """
    loss = int(loss)
    if loss < 1:
        raise ValueError("loss must be at least 1")
    return 2 * loss, loss // 2


def resilient(loss: int, points: int) -> Tuple[int, int]:
    """docs/PULP.md 2.5 and the Resilient talent (1.8): 1 Luck removes 1 point of Sanity loss.

    Returns (luck_cost, new_loss). ``points`` may not exceed the loss.
    """
    loss, points = int(loss), int(points)
    if points < 0 or points > loss:
        raise ValueError("points must be between 0 and the loss")
    return points, loss - points


# --- 2.6 staying conscious ----------------------------------------------------------------------

def stay_conscious_cost(round_number: int) -> int:
    """docs/PULP.md 2.6: 1 Luck for the first round, doubling each further round (1, 2, 4, 8...)."""
    n = int(round_number)
    if n < 1:
        raise ValueError("round_number starts at 1")
    return 2 ** (n - 1)


# --- 2.3 avoiding certain death -----------------------------------------------------------------

def avoid_death_eligible(luck: Optional[int]) -> bool:
    """docs/PULP.md 2.3: needs at least 30 Luck (all of it is spent)."""
    return luck is not None and int(luck) >= AVOID_DEATH_MIN


# --- 2.16 wounds --------------------------------------------------------------------------------

@dataclass(frozen=True)
class WoundOutcome:
    outcome: str                  # dead | dying | unconscious | con_roll | hurt
    hp_before: int
    damage: int
    hp_after: int
    max_hp: int


def wound_outcome(max_hp: int, current_hp: int, damage: int) -> WoundOutcome:
    """docs/PULP.md 2.16 (heroes have no major wounds).

    * one hit of at least the maximum: dead;
    * one hit of at least half the maximum that takes the hero to 0: dying;
    * otherwise reaching 0: unconscious;
    * one hit of at least half the maximum while still above 0: con_roll (CON roll to stay conscious);
    * otherwise: hurt.
    "Half" is compared exactly (damage x 2 >= maximum), so 11 is half of 22 and 12 is the least half of 23.
    Hit points stored above the maximum count as the maximum (CX9).
    """
    max_hp, current_hp, damage = int(max_hp), int(current_hp), int(damage)
    if max_hp < 1 or damage < 0 or current_hp < 0:
        raise ValueError("need max_hp >= 1, current_hp >= 0 and damage >= 0")
    current_hp = min(current_hp, max_hp)
    after = max(0, current_hp - damage)
    half = damage * 2 >= max_hp
    if damage >= max_hp:
        outcome = "dead"
    elif after == 0 and half:
        outcome = "dying"
    elif after == 0:
        outcome = "unconscious"
    elif half:
        outcome = "con_roll"
    else:
        outcome = "hurt"
    return WoundOutcome(outcome, current_hp, damage, after, max_hp)


# --- 2.15 healing -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Healing:
    kind: str
    dice: Tuple[int, ...]
    amount: int


def healing(kind: str, rng=None, extreme: bool = False, quick_healer: bool = False,
            medicine_success: bool = False) -> Healing:
    """docs/PULP.md 2.15.

    * first_aid, medicine: 1D4; an Extreme success gives 4 (always for Medicine and for
      First Aid when stabilizing; optional for ordinary First Aid, so the caller decides by
      passing ``extreme``).
    * natural: 2 a day, 3 with Quick Healer (talents.json); a successful daily Medicine roll adds 1.
      Assumption: with Quick Healer and a Medicine success that is 4 (the book says the
      Medicine roll increases the day's healing by one point).
    """
    if kind not in HEAL_KINDS:
        raise ValueError(f"unknown healing kind {kind!r}")
    if kind == "natural":
        amount = (quick_healer_per_day() if quick_healer else NATURAL_PER_DAY) + (1 if medicine_success else 0)
        return Healing(kind, (), amount)
    if extreme:
        return Healing(kind, (), 4)
    d = _die(rng, 4)
    return Healing(kind, (d,), d)


# --- talents ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class RolledTalent:
    table_roll: int               # 1D4: physical, mental, combat, miscellaneous
    entry_roll: int               # 1D10
    key: str


def talent_table_order() -> Dict[int, str]:
    """The talent tables by their 1D4 roll: {1: "physical", 2: "mental", ...} (docs/PULP.md 1.8)."""
    return {int(t["d4"]): t["key"] for t in data._raw("talents.json")["tables"]}


def random_talents(n: int, rng, exclude: Iterable[str] = ()) -> List[RolledTalent]:
    """docs/PULP.md 1.8: 1D4 for the table, then 1D10 for the talent; a duplicate (or a key in
    ``exclude``) is re-rolled, both dice again. Dice order: D4, D10 per attempt.

    CX14: only talents not in ``exclude`` can come up, so at most that many are returned (fewer
    than ``n`` when fewer remain; none, with no dice rolled, when every talent is excluded)."""
    n = int(n)
    if not 0 <= n <= 40:
        raise ValueError("n must be between 0 and 40")
    order = talent_table_order()
    by_roll = {(t.table, t.roll): t.key for t in data.talents().values()}
    taken = set(exclude)
    wanted = min(n, sum(1 for key in by_roll.values() if key not in taken))
    out: List[RolledTalent] = []
    while len(out) < wanted:
        table_roll = _die(rng, 4)
        entry_roll = _die(rng, 10)
        key = by_roll[(order[table_roll], entry_roll)]
        if key in taken:
            continue
        taken.add(key)
        out.append(RolledTalent(table_roll, entry_roll, key))
    return out


def insane_talent_key(name: str) -> str:
    """Key for an insane-talent table entry (the table has names, not keys): its name in
    lower case with non-letters as underscores, e.g. "Insane strength" -> "insane_strength"."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def insane_talents() -> Dict[str, "data.TableEntry"]:
    """docs/PULP.md 3.3: the insane talents by key."""
    return {insane_talent_key(e.name): e for e in data.tables()["insane_talents"].entries}


DEFAULT_TALENTS = 2              # 1.8: two pulp talents (1.20: a campaign may set 0-4)


def talents_in_force(archetype: Optional["data.Archetype"], allowed: Optional[int] = None) -> int:
    """The number of creation talents that applies: ``allowed``, else the archetype's number, else 2."""
    return int(allowed) if allowed is not None else (archetype.talent_count if archetype else DEFAULT_TALENTS)


def required_talents(archetype: Optional["data.Archetype"], allowed: Optional[int] = None) -> Tuple[str, ...]:
    """The talents a hero must take at creation (1.9: Cold Blooded and Mystic), only when at least one
    talent is allowed (FX9). The one rule for the creation check and the Talents screen (CX15)."""
    if archetype is None or talents_in_force(archetype, allowed) < 1:
        return ()
    return tuple(archetype.required_talents)


def missing_required_talents(held: Sequence[str], archetype: Optional["data.Archetype"], allowed: int) -> List[Msg]:
    """Shared by the creation check and the Mystic check on sheets that skip it."""
    errors = []
    for req in required_talents(archetype, allowed):
        if req not in held:
            t = data.talent(req)
            errors.append(Msg("talent_required_missing", key=t.name if t else req))
    return errors


def talent_problems(creation_talents: Sequence[str], archetype: Optional["data.Archetype"],
                    allowed: Optional[int] = None, bound: bool = False) -> Tuple[List[Msg], List[Msg]]:
    """Problems with a hero's creation talents (1.8, 1.9, 1.20): (errors, warnings).

    ``bound`` (sweep O): a draft whose campaign decides the number. More than it is then an error naming the talents
    to drop; fewer is an error too (batch fifteen C: the campaign's number is exact at every N, 0 meaning none).

    Errors block finishing: fewer than ``allowed`` talents (None: the archetype's number, else 2),
    or an archetype's required talent missing (Cold Blooded: Hardened, Mystic: Psychic Power) when at
    least one talent is allowed (with 0 allowed nothing can be required). More than the number in
    force is a warning only, since outside campaigns the default is not binding (1.20).
    """
    n = talents_in_force(archetype, allowed)
    have = len(list(dict.fromkeys(creation_talents)))
    errors: List[Msg] = []
    warnings: List[Msg] = []
    if bound and have > n:          # sweep O: a draft made for a campaign follows its number; say which to drop
        names = ", ".join(data.talent(k).name if data.talent(k) else k for k in dict.fromkeys(creation_talents))
        errors.append(Msg("sw_o_talents_over", have=have, n=n, drop=have - n, talents=names))
    elif have < n:
        errors.append(Msg("u1_talents_too_few_1" if n == 1 else "talents_too_few", have=have, n=n))   # lane U1
    elif have > n:
        warnings.append(Msg("ha_warn_talents_over_1" if have == 1 else "warn_talents_over", have=have, n=n))   # Ha3
    errors.extend(missing_required_talents(creation_talents, archetype, n))
    return errors, warnings


# --- core characteristic (1.3) ----------------------------------------------------------------

CORE_MIN, CORE_MAX = 70, 95       # 1.3: (1D6+13)x5; the quick-fire array's 90 (1.18) lies inside
CORE_VALUES = tuple(range(CORE_MIN, CORE_MAX + 1, 5))     # every value the core dice give: 70, 75 ... 95


def core_value_unusual(value: Optional[int]) -> bool:
    """CX12: a core value the core dice cannot give. Only a warning (the Keeper may agree to it):
    whether the value was rolled as the core is the stored ``core_pending`` flag, not the value."""
    return value is not None and int(value) not in CORE_VALUES


# --- psychic skills (1.17; book p. 25, 86) ----------------------------------------------------------

PSYCHIC_TALENT = "psychic_power"           # each one gives one psychic skill (p. 25)
PSYCHIC_SKILLS_PER_TALENT = 1
PSYCHIC_ROUTE_ARCHETYPES = ("mystic",)     # p. 86: the Mystic archetype and the Occultist and
PSYCHIC_ROUTE_OCCUPATIONS = ("occultist", "pulp_occultist", "pulp_yogi")   # Yogi occupations


def psychic_route_ok(archetype_key: Optional[str], occupation_key: Optional[str]) -> bool:
    """p. 86: psychic skills are open to a Mystic (archetype), an Occultist or a Yogi (occupations)
    (at the Keeper's discretion). Anyone else gets a note, not a block."""
    return archetype_key in PSYCHIC_ROUTE_ARCHETYPES or occupation_key in PSYCHIC_ROUTE_OCCUPATIONS


# --- roll tables (3.1, 3.2, 3.3, 4.3) -----------------------------------------------------------

@dataclass(frozen=True)
class TableRoll:
    table_key: str
    die: str
    roll: int
    entry: "data.TableEntry"


def roll_table(table_key: str, rng) -> TableRoll:
    """One roll on a table in data/pulp/tables.json (bout_real_time, bout_summary,
    insane_talents, failed_casting)."""
    table = data.tables().get(table_key)
    if table is None:
        raise ValueError(f"unknown table {table_key!r}")
    sides = int(table.die[2:])
    roll = _die(rng, sides)
    entry = next(e for e in table.entries if e.low <= roll <= e.high)
    return TableRoll(table_key, table.die, roll, entry)


# --- /check talent parts (talents.json / tables.json parts; docs/PULP.md "Talents in play") ----------

def talent_parts(key: str) -> Tuple["data.Part", ...]:
    """The parts of a pulp or insane talent (none for an unknown key)."""
    t = data.talent(key)
    if t is not None:
        return t.parts
    entry = insane_talents().get(key)
    return entry.parts if entry is not None else ()


def talent_key_for(text: object, keys: Iterable[str]) -> Optional[str]:
    """Lane T4, W7: which of the talents "keys" (pulp or insane) a talent typed as text names: its key or its display
    name, compared without case, spacing or punctuation ("Insane strength", "insane_strength", "Tough Guy"). None
    when it names none of them. The talents have English names only, so this covers every name the bot shows."""
    def norm(s: object) -> str:
        return re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")
    want = norm(text)
    if not want:
        return None
    for k in dict.fromkeys(keys):
        t = data.talent(k)
        entry = insane_talents().get(k)
        names = (k, t.name if t is not None else "", entry.name if entry is not None else "")
        if want in {norm(n) for n in names if n}:
            return k
    return None


@dataclass(frozen=True)
class HeldPart:
    talent: str                   # the talent key (pulp or insane)
    part: "data.Part"


# sweep O: the catalogue's fixed firearm and melee skills (migrations 002, 113; cocbot.specializations.slot_families).
# A part on every one of them is a part on any firearm (or melee) skill, so it is on a Firearms or Fighting
# specialization a player named as well ("Firearms (Air Rifle)", "Fighting (Bayonet)"). tests/test_pulp_talent_parts.py
# checks these lists against the catalogue.
FAMILY_MEMBERS: Dict[str, frozenset] = {
    "firearms": frozenset({"bow", "flamethrower", "handgun", "heavy_weapon", "machine_gun", "rifle_shotgun",
                           "submachine_gun"}),
    "fighting": frozenset({"axe", "brawl", "chainsaw", "flail", "garrote", "spear", "sword", "whip"}),
}


def check_parts(talent_keys: Iterable[str], subject_kind: str, subject_key: Optional[str], alias: str = ""
                ) -> Tuple[Tuple[HeldPart, ...], Tuple[HeldPart, ...]]:
    """(automatic, manual) parts of the held talents, pulp and insane, whose "check:" moments name this
    /check subject. ``subject_kind`` is "skill" (a skill key; a family skill covers its specializations) or
    "characteristic" (STR..EDU, SAN, LUCK as /check names them); a numeric target gets nothing. Creation
    parts never match (they have no moments). Insane talents have manual parts only (T3). ``alias``: the named
    roll the player typed (CheckTarget.alias, "idea" or "know"); a part whose ``except`` lists it does not
    match (lane T2, U7: Sharp Witted is on INT but not on Idea). A part with the any_skill_check moment matches
    every skill subject (lane T3, V3: Insane recall)."""
    if subject_kind not in ("skill", "characteristic") or not subject_key:
        return (), ()
    key = subject_key.upper() if subject_kind == "characteristic" else subject_key
    from cocbot.specializations import family_of
    family = family_of(key) if subject_kind == "skill" else None   # Linguist's Language covers French too
    auto: List[HeldPart] = []
    manual: List[HeldPart] = []
    for tk in dict.fromkeys(talent_keys):
        chosen = getattr(tk, "note", None)      # lane Hc: the held talent's choice (characters.models.HeldTalent)
        if tk == PSYCHIC_TALENT and chosen != key:
            continue                            # p. 25: only the named power has a cost
        for p in talent_parts(tk):
            subjects = p.subjects
            if alias and alias in p.except_aliases:
                continue
            if p.chosen and chosen:             # lane Hc: Fast Load is on the chosen firearm only, any firearm
                if key == chosen or family == chosen:       # skill, a named one too ("Firearms (Crossbow)")
                    (auto if p.mode == "auto" else manual).append(HeldPart(tk, p))
                continue
            if key in subjects or (family and family in subjects) or (
                    family in FAMILY_MEMBERS and FAMILY_MEMBERS[family] <= set(subjects)) or (   # sweep O
                    subject_kind == "skill" and data.ANY_SKILL_CHECK in p.on):   # lane T3, V3: any skill roll
                (auto if p.mode == "auto" else manual).append(HeldPart(tk, p))
    return tuple(auto), tuple(manual)


# Where each moment is used (T2f; the talent_luck refusal names them, T2b). Slash commands are not translated.
MOMENT_COMMANDS: Dict[str, Tuple[str, ...]] = {
    "check": ("/check",), "talent_luck": ("/pulp talent_luck",), "wound": ("/pulp wound",),
    "sanity_loss": ("/pulp sanity",), "heal": ("/pulp heal",),
    "luck_recovery": ("/pulp recover", "/keeper luck_recovery"), "talent_add": ("/pulp talent_add",),
    data.ANY_SKILL_CHECK: ("/check",),
}


def part_commands(part: "data.Part") -> Tuple[str, ...]:
    """The commands where a part's moments happen, in order, no repeats (none for a part with no moment)."""
    out: List[str] = []
    for m in part.on:
        for c in MOMENT_COMMANDS.get("check" if m.startswith(data.CHECK_PREFIX) else m, ()):
            if c not in out:
                out.append(c)
    return tuple(out)


def auto_commands(key: str) -> Tuple[str, ...]:
    """The commands in which the bot itself uses a talent (its automatic parts), e.g. Resilient: /pulp sanity."""
    out: List[str] = []
    for p in talent_parts(key):
        if p.mode == "auto":
            out.extend(c for c in part_commands(p) if c not in out)
    return tuple(out)


def check_modifiers(talent_keys: Iterable[str], subject_kind: str, subject_key: Optional[str], alias: str = ""
                    ) -> Tuple[int, Tuple[str, ...], Tuple[str, ...]]:
    """Bonus dice the hero's talents give a /check subject, from ``check_parts``: (bonus_dice, applied,
    reminders). At most one bonus die from talents in total; ``applied`` lists every talent with an
    automatic part here, ``reminders`` every other talent (pulp or insane) with a manual part here (shown,
    never applied)."""
    auto, manual = check_parts(talent_keys, subject_kind, subject_key, alias)
    applied = tuple(dict.fromkeys(h.talent for h in auto))
    reminders = tuple(k for k in dict.fromkeys(h.talent for h in manual) if k not in applied)
    return (1 if applied else 0), applied, reminders


# --- talent effects on a roll (lane T2; docs/PULP.md "Talents in play") --------------------------------------
# One step easier: Extreme -> Hard -> Regular (only above Regular). Bonus and penalty dice net against each other;
# MAX_DICE is the bot's limit on that net count.
EASIER = {"extreme": "hard", "hard": "regular"}
MAX_DICE = MAX_BONUS_PENALTY_DICE


def effect_possible(effect: str, net: int, difficulty: str) -> bool:
    """Whether a talent effect can act on a roll with this net dice count and required difficulty: a bonus die
    while the net count is below the limit; a penalty die dropped only while there is one (net below zero);
    one step easier only above Regular."""
    if effect == "bonus_die":
        return net < MAX_DICE
    if effect == "drop_penalty":
        return net < 0
    if effect == "easier":
        return difficulty in EASIER
    return False


def with_effect(effect: str, net: int, difficulty: str) -> Tuple[int, str]:
    """The (net dice count, required difficulty) after the effect (call ``effect_possible`` first)."""
    if not effect_possible(effect, net, difficulty):
        raise ValueError(f"{effect} is not possible at net {net}, {difficulty}")
    if effect == "easier":
        return net, EASIER[difficulty]
    return net + 1, difficulty


def keeper_choice(apply: Sequence[str]) -> bool:
    """Lane Tk: a part whose data gives two effects (Scary, Shadow, Handy: one level easier or a bonus die, as the
    Keeper decides). The one decision for every reader: such a part is used only before the roll (no button after it;
    the service refuses applying it), and who settles its effect is decided by roll_talents.settle."""
    return len(apply) >= 2


def after_roll_effect(apply: Sequence[str], net: int, difficulty: str) -> Optional[str]:
    """Lane T4, W1: the one effect a part can give after the roll is seen (its button), or None. A part with one
    effect gives it when it is possible. Lane Tk: a part with two (keeper_choice) gives none after the roll: it is
    named before the roll with `/check declare:`."""
    if keeper_choice(apply):
        return None
    if len(apply) == 1 and effect_possible(apply[0], net, difficulty):
        return apply[0]
    return None


def applied_tens(tens: Sequence[int], net: int, effect: str, extra_tens: Optional[int] = None) -> Tuple[List[int], int]:
    """The tens dice and net count of a roll after a talent applied to it once rolled (U4): a bonus die at a net
    count of zero or more rolls one more tens die (``extra_tens``) and appends it; at a negative count, and for
    a dropped penalty die, the last tens die is dropped; one step easier leaves the dice alone."""
    tens = list(tens)
    if len(tens) != abs(net) + 1:
        raise ValueError("one tens die per bonus or penalty die, plus one")
    if effect == "easier":
        return tens, net
    if effect == "bonus_die" and net >= 0:
        if net >= MAX_DICE:
            raise ValueError("at the bonus-dice limit")
        if extra_tens is None:
            raise ValueError("a bonus die needs the extra tens die")
        return tens + [int(extra_tens)], net + 1
    if effect in ("bonus_die", "drop_penalty") and net < 0:
        return tens[:-1], net + 1
    raise ValueError(f"{effect} is not possible at net {net}")


__all__ = [
    "AVOID_DEATH_HEAL_BONUS", "AVOID_DEATH_MIN", "FUMBLE_COST", "HEAL_KINDS", "Healing", "LUCK_MAX", "LuckRecovery",
    "RolledTalent", "SCRATCH_COST", "TableRoll", "WOUND_OUTCOMES", "WoundOutcome", "avoid_death_eligible",
    "CORE_MAX", "CORE_MIN", "PSYCHIC_ROUTE_ARCHETYPES", "PSYCHIC_ROUTE_OCCUPATIONS",
    "PSYCHIC_SKILLS_PER_TALENT", "PSYCHIC_TALENT", "core_value_unusual", "psychic_route_ok",
    "DEFAULT_TALENTS", "EASIER", "MAX_DICE", "after_roll_effect", "keeper_choice", "applied_tens", "talent_key_for", "effect_possible", "with_effect", "HeldPart", "check_modifiers", "check_parts", "lucky_die_sides", "MOMENT_COMMANDS", "auto_commands", "part_commands", "quick_healer_per_day",
    "talent_parts", "halve_sanity_loss", "talent_problems", "healing", "insane_talent_key", "insane_talents", "luck_recovery",
    "random_talents", "resilient", "roll_table", "stay_conscious_cost", "talent_table_order", "wound_outcome",
]
