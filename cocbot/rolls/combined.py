"""Batch 16, lane R: combined rolls (Keeper Rulebook pp. 55, 92, 407; Investigator Handbook p. 97; docs/ROLLS.md
"Combined rolls").

`/check also:` names a second skill or characteristic of the same investigator and `need:` whether both must succeed
or either is enough. Each subject reads its own prefix of the same tens dice. The lower level decides when both
are needed, the higher when either is enough. Luck buys the larger or smaller shortfall at each difficulty.
The readings of difficulty, dice, pushing, fumbles and ticks on such a roll are the bot's own (docs/ROLLS.md).
A tick is earned by each skill that itself succeeded, by the same rule as any roll (``improvement_check_earned``).
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, replace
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
    alias: str = ""         # needed only when matching talents before rolling
    bp: Optional[int] = None
    auto: Tuple[bool, bool] = (False, False)
    auto_keys: Tuple[Tuple[str, ...], Tuple[str, ...]] = ((), ())
    declared: int = 0       # 1 or 2 for a die declared on that subject


def draw(bp, also):
    """One units die. Each side uses only the first 1 + abs(net) tens, even when it goes first."""
    from cocbot.mechanics.dice import bp_candidates_from, roll_d100_bonus_penalty_candidates
    other = bp if also.bp is None else also.bp
    dice = roll_d100_bonus_penalty_candidates(max(abs(bp), abs(other)))

    def read_side(net):
        return bp_candidates_from(dice.ones, dice.tens_candidates[:1 + abs(net)], net).chosen

    first, second = read_side(bp), read_side(other)
    return replace(dice, chosen=first), dict(first=first, second=second, bp=other, auto=also.auto,
                                             auto_keys=also.auto_keys, declared=also.declared)


def on_read(roll):
    """Restore the first reading and the second side's modifiers for this attempt, including a push.
    Legacy rolls used the first reading and modifiers for both. Migration 014 requires effective = natural
    minus all Luck spent, so the scalar pair in storage counts down from the larger of the two numbers."""
    data = roll.dice.get("combined")
    if not data:
        return replace(roll, combined=replace(roll.combined, bp=roll.bonus_penalty))
    c = replace(roll.combined, bp=data["bp"], auto=tuple(data["auto"]),
                auto_keys=tuple(map(tuple, data["auto_keys"])), declared=data["declared"])
    first = data["first"]
    return replace(roll, combined=c, natural=first,
                   effective=_adjust(first, roll.natural_level, roll.luck_spent))


def _adjust(number, level, cost):
    if level in (SuccessLevel.CRITICAL, SuccessLevel.FUMBLE):
        return number
    return max(1, number - cost)


def natural_numbers(roll) -> Tuple[int, int]:
    return roll.natural, roll.dice.get("combined", {}).get("second", roll.natural)


def numbers(roll, cost: Optional[int] = None) -> Tuple[int, int]:
    """Each subject after the same spend. A zero cost reads the original dice."""
    if cost is None:
        cost = roll.luck_spent
    first, second = natural_numbers(roll)
    if not cost:
        return first, second
    a, b = natural_levels(roll)
    return _adjust(first, a, cost), _adjust(second, b, cost)


def shown_numbers(roll, original: bool = False) -> str:
    if getattr(roll, "combined", None) is None:
        return f"{roll.natural if original else roll.effective:02d}"
    return " / ".join(f"{n:02d}" for n in numbers(roll, 0 if original else None))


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


def levels(roll, cost=None) -> Tuple[SuccessLevel, SuccessLevel]:
    """(the first subject's level, the second's) of the roll as it stands (Luck included)."""
    if cost is None:
        cost = roll.luck_spent
    if not cost:
        return natural_levels(roll)
    a, b = numbers(roll, cost)
    first, second = natural_levels(roll)
    return (first if a == roll.natural else _level(a, roll.target, roll, True),
            second if b == natural_numbers(roll)[1] else _level(b, roll.combined.target, roll, True))


def natural_levels(roll) -> Tuple[SuccessLevel, SuccessLevel]:
    """(first, second) of the dice as rolled, before any Luck."""
    c = roll.combined
    return roll.natural_level, _level(natural_numbers(roll)[1], c.target, roll, False)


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
    for i, (kind, key, label, target, own, natural) in enumerate(subjects):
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
                                   natural=numbers(roll, 0)[i], effective=numbers(roll)[i],
                                   bonus_penalty=c.bp if i else roll.bonus_penalty,
                                   natural_level=natural, effective_level=level, combined=None)
    return None


def psychic_either(first, second, mode: str) -> bool:
    """Fix FX16 B-2 (Pulp Cthulhu p. 85: Telekinesis with Throw succeeds only under both; the bot's reading: any combined
    roll with a psychic power): "either is enough" asked for a roll that includes a psychic power skill."""
    from cocbot.pulp.psychic import costs
    return mode == EITHER and any(t.kind == "skill" and t.key in costs() for t in (first, second))


def prices(roll, targets):
    """The deciding side can change between Regular, Hard and Extreme. An unreachable side blocks only Both."""
    from cocbot.rolls.rules import LuckOption, _luck_threshold, meets
    facts = roll.facts()
    sides = list(zip(natural_numbers(roll), natural_levels(roll), (roll.target, roll.combined.target)))
    choices = {}
    for diff in targets:
        costs = []
        for number, level, target in sides:
            threshold = _luck_threshold(replace(facts, target=target), diff)
            if meets(level, diff):
                costs.append(0)
            elif level != SuccessLevel.FUMBLE and threshold >= 1:
                costs.append(number - threshold)
        if not costs or (roll.combined.mode == BOTH and len(costs) != 2):
            continue
        cost = (max if roll.combined.mode == BOTH else min)(costs)
        if cost > 0:
            verdict = _pick(levels(roll, cost), roll.combined.mode)
            choices[cost] = LuckOption(diff, cost, numbers(roll, cost)[0], verdict)
    return list(choices.values())


def second_earns(roll) -> bool:
    """Whether the second subject itself earns an improvement check on this roll (the same rule as any roll's)."""
    c = roll.combined
    if c is None or c.kind != "skill":
        return False
    from cocbot.rolls.rules import improvement_check_earned
    return improvement_check_earned(c.kind, roll.attempt, natural_levels(roll)[1], roll.difficulty, roll.luck_spent,
                                    roll.rules.ruleset, talent_withholds=bool(roll.no_improvement_talent and c.declared == 2),
                                    replaced=roll.replaced_by is not None, subject_key=c.key,
                                    bonus_penalty=c.bp, on=roll.rules.improvement_on)


# --- before the roll -----------------------------------------------------------------------------------------------
NOT_WITH = ("opposed", "bullets", "shots", "range", "weapon")


def not_with(**given) -> Optional[str]:
    """The first /check option a combined roll is refused with (an attack or an opposed roll), or None."""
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
    """Put the psychic skill first for payment. With two psychic skills, prefer the named power."""
    from cocbot.pulp.psychic import costs
    from cocbot.pulp.psychic_points import chosen
    powers = costs()
    if second.kind != "skill" or second.key not in powers:
        return False
    return first.kind != "skill" or first.key not in powers or chosen(second.investigator.talents) == second.key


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


def subjects(roll) -> Tuple[str, str]:
    """Keep both readings and the verdict within the campaign's 200-character summary."""
    a, b = numbers(roll)
    return (f"{first_name(roll)[:55]} {roll.target} → {a:02d}",
            f"{roll.combined.label[:55]} {roll.combined.target} → {b:02d}")


def summary(roll) -> str:
    return " + ".join(subjects(roll))


def history(roll) -> str:
    from cocbot.i18n import render
    return render("fx17d_history", "en", id=roll.id, subjects=summary(roll), difficulty=roll.difficulty,
                  mode=roll.combined.mode, level=render(f"lvl_{verdict_level(roll).name}", "en"))


def dice_line(roll, lang: str) -> str:
    from cocbot.i18n import render
    return render("fx17d_dice", lang, ones=roll.dice["ones"], tens=" ".join(map(str, roll.dice["tens"])))


def lines(roll, lang: str) -> List[str]:
    """What a combined roll's post says: the roll against each value with its own level, then the verdict."""
    c = getattr(roll, "combined", None)
    if c is None:
        return []
    from cocbot.i18n import render
    from cocbot.rolls.rules import meets
    first, second = levels(roll)

    def used(bp, language):
        if not bp:
            return render("fx17d_plain", language)
        mode = "b15r_bonus" if bp > 0 else "b15r_penalty"
        mode = render(mode + ("1" if abs(bp) == 1 else ""), language, n=abs(bp))
        return render("fx17d_prefix", language, count=1 + abs(bp), mode=mode)

    def part(name, target, level, bp, number):
        mark = "✅" if meets(level, roll.difficulty) else "❌"
        return render("fx17d_side", lang, subject=name, target=target, number=f"{number:02d}", mark=mark,
                      dice={code: used(bp, code) for code in ("en", "zh")},
                      level={code: render(f"lvl_{level.name}", code) for code in ("en", "zh")})
    name = first_name(roll)
    a, b = numbers(roll)
    out = [part(name, roll.target, first, roll.bonus_penalty, a), part(c.label, c.target, second, c.bp, b)]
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


__all__ = ["BOTH", "Combined", "EITHER", "MODES", "as_skill", "levels", "lines", "natural_levels",
           "dice_line", "draw", "history", "natural_numbers", "numbers", "on_read", "prices",
           "shown_numbers", "subjects", "summary",
           "natural_verdict", "not_with", "plan_refusal", "psychic_either", "psychic_first", "push_refusal", "read", "second_earns",
           "shown_level", "store", "tag", "verdict_level"]
