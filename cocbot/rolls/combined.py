"""Batch 16, lane R: combined rolls (Keeper Rulebook pp. 55, 92, 407; Investigator Handbook p. 97; docs/ROLLS.md
"Combined rolls").

`/check also:` names a second skill or characteristic of the same investigator and `need:` whether both must succeed
or either is enough. ONE roll is made, with the typed difficulty and dice; it is compared with each value, each with
its own level of success. The verdict is the level that decides: the lower of the two when both are needed, the higher
when either is enough (the same number against two values: a higher value never gives a lower level). Everything that
follows the roll follows the verdict, decided here (``verdict_level``): ``Roll.met`` and ``Roll.headline``, Push
(the pushed roll is again one roll against both), and Luck, priced against the value the verdict needs
(``deciding_target``: the lower one when both are needed, the higher when either is enough). The books say nothing of
difficulty, dice, pushing, fumbles or ticks on such a roll; the readings here are the bot's own (docs/ROLLS.md).
A tick is earned by each skill that itself succeeded, by the same rule as any roll (``improvement_check_earned``).
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot.mechanics.checks import SuccessLevel

BOTH, EITHER = "both", "either"
MODES = (BOTH, EITHER)


@dataclass(frozen=True)
class Combined:
    """The second subject of a combined roll, as stored with its first roll (migration 137)."""
    kind: str               # "skill" | "characteristic"
    key: str
    label: str
    target: int
    mode: str               # BOTH | EITHER


def _first_id(roll_id: int, attempt: Optional[str], parent: Optional[int]) -> int:
    return int(parent) if attempt == "pushed" and parent is not None else int(roll_id)


def read(conn: sqlite3.Connection, roll_id: int, attempt: Optional[str] = None,
         parent: Optional[int] = None) -> Optional[Combined]:
    """The combined subject of a roll (a pushed roll: its first roll's), or None: not a combined roll."""
    r = conn.execute("SELECT subject_kind, subject_key, subject_label, target, mode FROM roll_combined WHERE roll_id=?",
                     (_first_id(roll_id, attempt, parent),)).fetchone()
    return None if r is None else Combined(str(r[0]), str(r[1]), str(r[2]), int(r[3]), str(r[4]))


def store(conn: sqlite3.Connection, roll_id: int, c: Combined) -> None:
    """In the caller's transaction (RollService.roll_check), with the roll row."""
    conn.execute("INSERT INTO roll_combined (roll_id, subject_kind, subject_key, subject_label, target, mode) "
                 "VALUES (?,?,?,?,?,?)", (int(roll_id), c.kind, c.key, c.label[:100], int(c.target), c.mode))


# --- judging: pure, from the stored roll ------------------------------------------------------------------------
def _rank(level: SuccessLevel) -> int:
    from cocbot.rolls.rules import _LEVEL_RANK
    return _LEVEL_RANK[level]


def _level(number: int, target: int, roll, adjusted: bool) -> SuccessLevel:
    from cocbot.rolls.rules import luck_adjusted_level, roll_level
    rules = roll.rules.to_check_rules()
    if adjusted:
        return luck_adjusted_level(int(number), int(target), rules, roll.difficulty)
    return roll_level(int(number), int(target), roll.difficulty, rules)


def levels(roll) -> Tuple[SuccessLevel, SuccessLevel]:
    """(the first subject's level, the second's) of the roll as it stands (Luck included)."""
    c = roll.combined
    return roll.effective_level, _level(roll.effective, c.target, roll, bool(roll.luck_spent))


def natural_levels(roll) -> Tuple[SuccessLevel, SuccessLevel]:
    """(first, second) of the dice as rolled, before any Luck."""
    c = roll.combined
    return roll.natural_level, _level(roll.natural, c.target, roll, False)


def _pick(pair: Tuple[SuccessLevel, SuccessLevel], mode: str) -> SuccessLevel:
    a, b = pair
    if mode == BOTH:
        return a if _rank(a) <= _rank(b) else b
    return a if _rank(a) >= _rank(b) else b


def verdict_level(roll) -> SuccessLevel:
    """THE one decision of a combined roll's result, for everything that follows it: the lower level of the two when
    both are needed, the higher when either is enough."""
    return _pick(levels(roll), roll.combined.mode)


def shown_level(roll) -> SuccessLevel:
    """The level a line about the roll's result names: a combined roll's verdict, else the roll's own level."""
    return verdict_level(roll) if getattr(roll, "combined", None) is not None else roll.effective_level


def natural_verdict(roll) -> SuccessLevel:
    """The verdict of the dice as rolled (a fumble here refuses Push, as a fumbled roll's does)."""
    return _pick(natural_levels(roll), roll.combined.mode)


def as_skill(roll, keys, fumble: bool = False):
    """Fix FX16 B-1 and B-1b, the bot's own reading: the roll as an offer that belongs to ONE skill reads it (Heal for
    First Aid or Medicine, Treat and the fumble's harm for Psychoanalysis, the fatal choice of a fumbled or failed pushed
    First Aid). ``keys``: the skill keys the offer belongs to, or a test of a key. A plain roll: itself when its skill
    is one of them, else None. A combined roll: that skill in either position, seen as a roll of it alone. For a
    success's offer and a failed push's consequence, only when its own result and the verdict agree: both succeeded (its
    level the LOWER of the skill's own and the verdict's) or both failed (the skill's own level). ``fumble``: for a
    fumble's consequence, which belongs to the skill it is printed for: when that skill's own comparison is a fumble,
    whatever the verdict. None when the skill is not a subject or the condition is not met."""
    if roll is None:
        return None
    has = keys if callable(keys) else (lambda k: k in keys)
    c = getattr(roll, "combined", None)
    if c is None:
        return roll if roll.subject_kind == "skill" and roll.subject_key and has(roll.subject_key) else None
    import dataclasses
    from cocbot.rolls.rules import meets
    verdict = verdict_level(roll)
    ok = meets(verdict, roll.difficulty)
    (first, second), (n_first, n_second) = levels(roll), natural_levels(roll)
    subjects = [(roll.subject_kind, roll.subject_key, roll.subject_label, roll.target, first, n_first),
                (c.kind, c.key, c.label, c.target, second, n_second)]
    for kind, key, label, target, own, natural in subjects:
        if kind != "skill" or not key or not has(key):
            continue
        if fumble:
            if SuccessLevel.FUMBLE not in (own, natural):
                continue
            level = own
        elif meets(own, roll.difficulty) != ok:
            continue
        else:
            level = (own if _rank(own) <= _rank(verdict) else verdict) if ok else own
        return dataclasses.replace(roll, subject_kind="skill", subject_key=key, subject_label=label, target=int(target),
                                   natural_level=natural, effective_level=level, combined=None)
    return None


def psychic_either(first, second, mode: str) -> bool:
    """Fix FX16 B-2 (Pulp Cthulhu p. 85: Telekinesis with Throw succeeds only under both; the bot's reading: any combined
    roll with a psychic power): "either is enough" asked for a roll that includes a psychic power skill."""
    from cocbot.pulp.psychic import costs
    return mode == EITHER and any(t.kind == "skill" and t.key in costs() for t in (first, second))


def deciding_target(roll) -> int:
    """The value the verdict needs, so the one Luck is priced against: the lower when both are needed, the higher
    when either is enough."""
    a, b = int(roll.target), int(roll.combined.target)
    return min(a, b) if roll.combined.mode == BOTH else max(a, b)


def second_earns(roll) -> bool:
    """Whether the second subject itself earns an improvement check on this roll (the same rule as any roll's)."""
    c = roll.combined
    if c is None or c.kind != "skill":
        return False
    from cocbot.rolls.rules import improvement_check_earned
    return improvement_check_earned(c.kind, roll.attempt, natural_levels(roll)[1], roll.difficulty, roll.luck_spent,
                                    roll.rules.ruleset, talent_withholds=roll.no_improvement_talent is not None,
                                    replaced=roll.replaced_by is not None, subject_key=c.key,
                                    bonus_penalty=roll.bonus_penalty, on=roll.rules.improvement_on)


# --- before the roll -----------------------------------------------------------------------------------------------
NOT_WITH = ("opposed", "bullets", "shots", "range", "weapon", "declare")


def not_with(**given) -> Optional[str]:
    """The first /check option a combined roll is refused with (an attack, an opposed roll, a declared talent), or
    None."""
    for name in NOT_WITH:
        if given.get(name):
            return name
    return None


RESULT_SKILLS = ("first_aid", "medicine", "psychoanalysis")     # fix FX16 L-1: never part of a combined roll


def plan_refusal(conn: sqlite3.Connection, first, second) -> Optional[str]:
    """Why these two check targets cannot make a combined roll (an i18n code), or None. Both a skill or characteristic
    of the same investigator; not the same subject twice; neither Sanity nor Luck; no weapon skill but Throw (an attack
    is not a combined roll; Throw without a weapon is: Pulp Cthulhu p. 85)."""
    from cocbot.rolls.rules import NO_DICE_SUBJECTS
    for t in (first, second):
        if t.kind not in ("skill", "characteristic") or t.investigator is None:
            return "b16r_need_subject"
        if t.kind == "characteristic" and str(t.key).upper() in NO_DICE_SUBJECTS:
            return "b16r_not_san_luck"
    if first.investigator.id != second.investigator.id:
        return "b16r_need_subject"
    if (first.kind, first.key) == (second.kind, second.key):
        return "b16r_same_twice"
    from cocbot import combat as C
    for t in (first, second):
        if t.kind == "skill" and t.key != "throw" and C.family(conn, t.key) is not None:
            return "b16r_not_attack"
    for t in (first, second):       # fix FX16 L-1: a roll the bot turns into hit points, Sanity or a death is made alone
        if t.kind == "skill" and t.key in RESULT_SKILLS:
            return "fx16l_not_healing"
    return None


def psychic_first(first, second) -> bool:
    """Whether the second subject is a psychic power and the first is not: the power is then rolled as the first
    subject, so its cost is asked as for any roll of it (cocbot.pulp.psychic)."""
    from cocbot.pulp.psychic import costs
    return (second.kind == "skill" and second.key in costs()
            and not (first.kind == "skill" and first.key in costs()))


# --- after the roll ------------------------------------------------------------------------------------------------
def _never_pushed(conn: sqlite3.Connection, key: str) -> bool:
    if key in ("dodge", "artillery"):
        return True
    r = conn.execute("SELECT category_key FROM skill_defs WHERE key=?", (key,)).fetchone()
    return r is not None and r[0] in ("combat", "shooting")


def push_refusal(conn: sqlite3.Connection, roll):
    """Why a combined roll cannot be pushed beyond what any roll's refusal says (a Msg), or None: a second subject
    never pushed on its own (Dodge, a combat skill), and Telekinesis with Throw (Pulp Cthulhu p. 85)."""
    c = getattr(roll, "combined", None)
    if c is None:
        return None
    from cocbot.i18n import Msg
    keys = {roll.subject_key, c.key}
    if {"telekinesis", "throw"} <= keys:
        return Msg("b16r_push_tk")
    if c.kind == "skill" and _never_pushed(conn, c.key):
        return Msg("cs_c_push_not_combat")
    return None


_DETAIL = re.compile(r" \((trained|characteristic|current|base[^)]*)\)$")


def first_name(roll) -> str:
    """The first subject's name without the detail the roll row's label carries ("Spot Hidden (trained)")."""
    return _DETAIL.sub("", str(roll.subject_label))


def title(roll) -> str:
    """The post's title subject: both names."""
    return f"{first_name(roll)} + {roll.combined.label}"


def lines(roll, lang: str) -> List[str]:
    """What a combined roll's post says: the roll against each value with its own level, then the verdict."""
    c = getattr(roll, "combined", None)
    if c is None:
        return []
    from cocbot.i18n import render
    from cocbot.rolls.rules import meets
    first, second = levels(roll)

    def part(name, target, level):
        mark = "✅" if meets(level, roll.difficulty) else "❌"
        return render("b16r_against", lang, subject=name, target=target, level=render(f"lvl_{level.name}", lang),
                      mark=mark)
    name = first_name(roll)
    out = [render("b16r_line", lang, number=f"{roll.effective:02d}",
                  first=part(name, roll.target, first), second=part(c.label, c.target, second))]
    met_first, met_second = meets(first, roll.difficulty), meets(second, roll.difficulty)
    if c.mode == BOTH:
        if met_first and met_second:
            out.append(render("b16r_both_met", lang))
        else:
            missed = [n for n, m in ((name, met_first), (c.label, met_second)) if not m]
            out.append(render("b16r_both_missed", lang, which=" / ".join(missed)))
    else:
        made = [n for n, m in ((name, met_first), (c.label, met_second)) if m]
        out.append(render("b16r_either_met", lang, which=" / ".join(made)) if made
                   else render("b16r_either_missed", lang))
    return out


def tag(roll, lang: str) -> Optional[str]:
    """/rolls: the second subject and the mode, on the roll's line."""
    c = getattr(roll, "combined", None)
    if c is None:
        return None
    from cocbot.i18n import render
    return render(f"b16r_tag_{c.mode}", lang, subject=c.label, target=c.target)


__all__ = ["BOTH", "Combined", "EITHER", "MODES", "as_skill", "deciding_target", "levels", "lines", "natural_levels",
           "natural_verdict", "not_with", "plan_refusal", "psychic_either", "psychic_first", "push_refusal", "read", "second_earns",
           "shown_level", "store", "tag", "verdict_level"]
