"""The verdict on one stored attempt. Read the current row after a write.

A push or replacement has its own dice and inherits declarations from the root.
History still shows each attempt. Pending psychic payments follow the current
attempt, while settled payments keep the verdict saved at settlement.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional, Tuple, Union

from cocbot.mechanics.checks import CheckResult, SuccessLevel as Level
from cocbot.rolls.rules import REGULAR, _LEVEL_RANK, headline_level, meets, roll_level

if TYPE_CHECKING:
    from cocbot.pulp.augment import Reading
    from cocbot.rolls.service import Roll


@dataclass(frozen=True)
class Context:
    """Facts stored outside the roll row, read in the same transaction."""
    augmentation: Optional[Reading] = None
    augmented_run: bool = False
    keeper_hit: Optional[bool] = None
    jam: Optional[Tuple[str, int]] = None
    critical_required: bool = False
    unfired: bool = False


def unfired(pick, natural) -> bool:
    """Ammo is counted before a replacement is linked. A thrown item or placed charge is spent even on a dud."""
    from cocbot import combat
    return (pick is not None and natural is not None and pick.skill not in (combat.THROW_SKILL, "demolitions")
            and combat.malfunctioned(natural, pick.malfunction))


def _malfunction(conn, roll, pick):
    """Use a saved shot when available, otherwise the weapon chosen for the chain."""
    from cocbot import combat
    if roll.subject_kind == "skill" and roll.investigator_id is not None:
        shot = combat._shot_of(conn, roll.id)
        if shot:
            (name, detail), row = shot
            if row.get("malfunction"):
                return name, int(detail.get("malfunction_at") or row["natural"])
            return None
    if pick and pick.malfunction is not None and combat.jammed(
            combat.family(conn, pick.skill), roll.natural, roll.natural_level, pick.malfunction):
        return pick.name, int(pick.malfunction)
    return None


def read_context(conn, roll: Roll) -> Context:
    """Load the weapon, volley and declaration for this attempt without walking the run."""
    if roll.subject_kind not in ("skill", "numeric"):
        return Context()
    from cocbot import combat
    from cocbot.pulp import augment, runs
    grade = augment.reading(conn, roll)
    augmented_run, choice = False, None
    if grade and roll.investigator_id is not None:
        root = runs._root(conn, roll.id)
        augmented_run = runs.set_run_of(conn, root) is not None
        if augmented_run:
            row = conn.execute("SELECT hit FROM talent_run_choices WHERE roll_id=?", (root,)).fetchone()
            if row:
                choice = bool(row[0])
    from cocbot.combat_pick import of_roll
    pick = of_roll(conn, roll.id)
    jam = _malfunction(conn, roll, pick)
    volley = combat._volley_of(conn, roll.id) if roll.subject_kind == "skill" else None
    if volley and volley.get("malfunction") and not jam:
        jam = ("", roll.natural)  # older sets without a weapon pick
    return Context(grade, augmented_run, choice, jam, bool(volley and volley.get("difficulty") == "critical"),
                   unfired(pick, roll.natural))


@dataclass(frozen=True)
class Subject:
    """One comparison, independent of the other subject and of augmentation.

    number: this subject's own percentile after Luck.
    level: the level reached against this subject's target.
    passed: whether that level meets the requested difficulty.
    natural: this subject's level before Luck, used for its improvement tick.
    natural_passed: whether its own dice met the request before Luck.
    follow_up: a combined skill must agree with the whole roll and cannot exceed its success grade.
    """
    number: int
    level: Level
    passed: bool
    natural: Level
    natural_passed: bool
    follow_up: Optional[Level]


@dataclass(frozen=True)
class Outcome:
    """One result for follow-ups and presentation.

    passed: final verdict after difficulty, augmentation, ruling and weapon restrictions.
    level: final grade, retaining a fumble on failure and granting at least Regular on a pass.
    rolled: grade after Luck before overrides, for displaying the actual comparison.
    natural: grade before Luck, taking Both or Either for a combined push or Luck refusal.
    subjects: individual skill results in storage order, including each skill's own tick dice.
    waiting: a partial augmentation in a run still needs the Keeper's decision.
    malfunction: weapon name and jam threshold when the weapon did not fire.
    unfired: a jam leaves a single round in the weapon, except for thrown or placed items.
    critical_miss: an automatic volley required a Critical and did not get one.
    fumble: the dice fumbled, even if the weapon also jammed.
    critical: the dice scored a Critical, which Luck cannot buy.
    extreme: a passing Extreme or Critical, before weapon and defence modifiers.
    regular_level: waiting CON and INT checks use Regular even on older rows.
    regular_passed: judgement and all waiting follow-ups use the same Regular verdict.
    lowered_to_one: only a Luck purchase of 01 can break an opposed Extreme tie.
    talent_passed: failure costs use the declared subject or the talent's own comparison.
    talent_number: the percentile of that subject after Luck.
    talent_target: the talent's separate target, absent for a subject's own comparison.
    """
    passed: bool
    level: Level
    rolled: Level
    natural: Level
    subjects: Tuple[Subject, ...]
    waiting: bool
    malfunction: Optional[Tuple[str, int]]
    critical_miss: bool
    regular_level: Level
    lowered_to_one: bool
    talent_passed: bool
    talent_number: int
    talent_target: Optional[int] = None
    unfired: bool = False

    @property
    def regular_passed(self) -> bool:
        return meets(self.regular_level, REGULAR)

    @property
    def fumble(self) -> bool:
        return self.natural == Level.FUMBLE

    @property
    def critical(self) -> bool:
        return self.rolled == Level.CRITICAL

    @property
    def extreme(self) -> bool:
        return self.passed and self.level in (Level.EXTREME, Level.CRITICAL)


def combined_grade(levels: Tuple[Level, Level], mode: str) -> Level:
    """Both needs the weaker result. Either takes the stronger one."""
    from cocbot.rolls.combined import BOTH
    return (min if mode == BOTH else max)(levels, key=_LEVEL_RANK.__getitem__)


def outcome(roll: Union[Roll, CheckResult], *, critical_required: bool = False, versus: Optional[int] = None) -> Outcome:
    """Read one attempt, including immediate Regular checks such as self-help.

    A volley supplies its Critical requirement until the set is stored. A talent
    may supply its own target for the failure cost without changing the check.
    """
    if isinstance(roll, CheckResult):
        passed = meets(roll.level, REGULAR)
        subject = Subject(roll.roll, roll.level, passed, roll.level, passed, roll.level)
        return Outcome(passed=passed, level=roll.level, rolled=roll.level, natural=roll.level, subjects=(subject,),
                       waiting=False, malfunction=None, critical_miss=False, regular_level=roll.level,
                       lowered_to_one=False, talent_passed=passed, talent_number=roll.roll)

    difficulty = roll.difficulty
    if roll.combined:
        from cocbot.rolls import combined
        levels, dice = combined.levels(roll), combined.natural_levels(roll)
        numbers = combined.numbers(roll)
        rolled = combined_grade(levels, roll.combined.mode)
        natural = combined_grade(dice, roll.combined.mode)
    else:
        rolled, natural = roll.effective_level, roll.natural_level
        levels, dice, numbers = (rolled,), (natural,), (roll.effective,)
    ctx = roll.context
    critical_miss = (critical_required or ctx.critical_required) and rolled != Level.CRITICAL
    waiting = False
    passed = meets(rolled, difficulty)
    if ctx.jam or critical_miss:
        passed = False
    elif ctx.augmentation:
        grade = ctx.augmentation.outcome
        passed = grade != "none"
        if ctx.augmented_run and grade == "partial":
            waiting = ctx.keeper_hit is None
            passed = ctx.keeper_hit is True

    level = headline_level(rolled, difficulty)
    if not passed:
        level = Level.FUMBLE if rolled == Level.FUMBLE else Level.FAIL
    elif not meets(level, REGULAR):
        level = Level.SUCCESS
    regular = level
    if difficulty != REGULAR and roll.subject_kind == "characteristic" and not roll.combined:
        regular = roll_level(roll.effective, roll.target, REGULAR, roll.rules.to_check_rules())
    subjects = []
    for number, own, raw in zip(numbers, levels, dice):
        ok = meets(own, difficulty)
        follow = level
        if roll.combined:
            follow = own
            if ok != passed:
                follow = None
            elif ok and _LEVEL_RANK[own] > _LEVEL_RANK[rolled]:
                follow = rolled
        subjects.append(Subject(number, own, ok, raw, meets(raw, difficulty), follow))

    talent_passed, number = passed, roll.effective
    if roll.combined and roll.combined.declared:
        side = subjects[roll.combined.declared - 1]
        talent_passed, number, versus = side.passed, side.number, None
    elif versus:
        comparison = roll_level(number, int(versus), difficulty, roll.rules.to_check_rules())
        talent_passed = meets(comparison, difficulty)
    return Outcome(passed=passed, level=level, rolled=rolled, natural=natural, subjects=tuple(subjects),
                   waiting=waiting, malfunction=ctx.jam, critical_miss=critical_miss, regular_level=regular,
                   lowered_to_one=bool(roll.luck_spent and roll.effective == 1), talent_passed=talent_passed,
                   talent_number=number, talent_target=versus, unfired=ctx.unfired)
