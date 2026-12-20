"""Required difficulty and Luck-spending rules (pure functions, no database).

Sources and verification status: docs/ROLLS.md §2. Every Luck restriction
lives in ``luck_eligibility`` so a rules correction is a single change.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot.mechanics.checks import CheckRules, SuccessLevel, success_level

REGULAR, HARD, EXTREME = "regular", "hard", "extreme"
DIFFICULTIES = (REGULAR, HARD, EXTREME)
LUCK_WINDOW_SECONDS = 30 * 60      # Luck is spent right after the roll; old buttons expire

_LEVEL_RANK = {
    SuccessLevel.FUMBLE: -1, SuccessLevel.FAIL: 0, SuccessLevel.SUCCESS: 1,
    SuccessLevel.HARD: 2, SuccessLevel.EXTREME: 3, SuccessLevel.CRITICAL: 4,
}
_DIFFICULTY_RANK = {REGULAR: 1, HARD: 2, EXTREME: 3}
_NO_LUCK_SUBJECTS = {"LUCK": "luck_not_on_luck", "SAN": "luck_not_on_san"}
NO_DICE_SUBJECTS = ("SAN", "LUCK")          # rolled without bonus or penalty dice (KRB p. 154; IH p. 220)
NO_IMPROVEMENT_SKILLS = ("credit_rating", "cthulhu_mythos")     # never earn a check (KRB p. 94)


def level_from_name(name: str) -> SuccessLevel:
    return SuccessLevel[name] if name in SuccessLevel.__members__ else SuccessLevel(name)


def meets(level: SuccessLevel, difficulty: str) -> bool:
    """A Critical meets every difficulty; a Fumble or Failure meets none."""
    return _LEVEL_RANK[level] >= _DIFFICULTY_RANK[difficulty]


def threshold(target: int, difficulty: str) -> int:
    """Highest roll that meets ``difficulty`` (Hard = half, Extreme = fifth, rounded down)."""
    return {REGULAR: target, HARD: target // 2, EXTREME: target // 5}[difficulty]


def roll_level(roll: int, target: int, difficulty: str, rules: CheckRules) -> SuccessLevel:
    """The level of a roll on a check at ``difficulty``: the one decision of the fumble range, which follows the
    number the roll had to reach, not the full target (KRB pp. 90-91; docs/ROLLS.md §2)."""
    return success_level(roll, target, rules, required=threshold(int(target), difficulty))


def headline_level(level: SuccessLevel, difficulty: str) -> SuccessLevel:
    """The level a result is headed with: a success short of the required difficulty is headed as a failure (the
    level actually rolled is shown under it)."""
    if meets(level, difficulty) or level in (SuccessLevel.FAIL, SuccessLevel.FUMBLE):
        return level
    return SuccessLevel.FAIL


def luck_adjusted_level(effective: int, target: int, rules: CheckRules, difficulty: str = REGULAR) -> SuccessLevel:
    """A Luck-adjusted result is never a Critical: at most an Extreme success (docs/ROLLS.md §2)."""
    level = roll_level(effective, target, difficulty, rules)
    return SuccessLevel.EXTREME if level == SuccessLevel.CRITICAL else level


@dataclass(frozen=True)
class LuckOption:
    difficulty: str
    cost: int
    effective: int
    level: SuccessLevel


@dataclass(frozen=True)
class RollFacts:
    """The parts of a stored roll that decide Luck eligibility."""
    subject_kind: str
    subject_key: Optional[str]
    has_investigator: bool
    attempt: str
    natural: int
    natural_level: SuccessLevel
    target: int
    difficulty: str
    luck_spent: int
    rules: CheckRules
    rules_allow_luck: bool
    luck_scope: str
    luck_cap: int = 0              # most Luck one roll may take (Pulp option); 0 = no limit
    pulp: bool = False             # closing sweep C, C-10: Pulp rules (Luck may buy 01, an Extreme success: P p. 62)


def upgrade_targets(facts: RollFacts) -> List[str]:
    """Difficulties Luck could buy: at least the required one and better than the natural result.

    A failed roll can be raised to the required level (or beyond); an existing
    success can be upgraded, e.g. Regular → Hard or Hard → Extreme (docs/ROLLS.md §2).
    """
    natural_rank = _LEVEL_RANK[facts.natural_level]
    return [d for d in DIFFICULTIES
            if _DIFFICULTY_RANK[d] >= _DIFFICULTY_RANK[facts.difficulty] and _DIFFICULTY_RANK[d] > natural_rank]


def improvement_check_earned(subject_kind: str, attempt: str, natural_level: SuccessLevel,
                             difficulty: str, luck_spent: int = 0, ruleset: str = "coc7e", *,
                             talent_withholds: bool = False, replaced: bool = False,
                             subject_key: Optional[str] = None, bonus_penalty: int = 0, on: str = "success") -> bool:
    """Whether a roll earns a skill improvement check (docs/ROLLS.md §2, "Improvement checks").

    * Only skills improve through checks: characteristic, Luck, SAN and plain
      numeric rolls never earn one.
    * A roll with any Luck spent earns nothing, in both rulesets: a failure Luck turned into a success and a success
      Luck raised alike (Keeper Rulebook p. 99; Pulp Cthulhu p. 61; batch 16 P1-7, the owner chose the books over the
      staff ruling the bot followed before).
    * A pushed roll is judged like any other: its success earns a check as usual (lane Pp; docs/ROLLS.md).
    * A roll made with a bonus die (the net dice as rolled, after talents) earns nothing; Credit Rating and
      Cthulhu Mythos never earn one (KRB p. 94).
    * Talents (lane T2, from the talent rows): a roll replaced by another (a talent applied after it)
      earns nothing; a roll made with a talent part marked no_improvement (Master of Disguise's die
      bought with Luck) earns nothing (docs/PULP.md "Talents in play").
    * Lane B3, the campaign's house rule (``on="failure"``, CampaignRules.improvement_on): a FAILED skill roll earns
      it instead of a success, with the same exclusions; a fumble and a roll with any Luck spent earn nothing (ours).
    """
    if replaced or talent_withholds or bonus_penalty > 0 or subject_key in NO_IMPROVEMENT_SKILLS:
        return False
    if on == "failure":
        return (subject_kind == "skill" and not luck_spent and natural_level != SuccessLevel.FUMBLE
                and not meets(natural_level, difficulty))
    if luck_spent:                                      # batch 16 P1-7: both books
        return False
    return subject_kind == "skill" and meets(natural_level, difficulty)


def _over_cap(facts: RollFacts, cost: int) -> bool:
    return bool(facts.luck_cap) and cost > facts.luck_cap


def _luck_threshold(facts: RollFacts, difficulty: str) -> int:
    """The number Luck buys the roll down to for this difficulty. Closing sweep C, C-10 (Pulp Cthulhu p. 62): under
    Pulp rules a roll bought down to 01 is an Extreme success, so a level whose threshold rounds down to 0 is met by
    01. Fix run FXCLC, C-4: not for a target of 0 (Cthulhu Mythos 0, Credit Rating 0), which has no success level to
    buy (docs/ROLLS.md, "Target values"; Pulp Cthulhu p. 62 does not settle it: ours)."""
    th = threshold(facts.target, difficulty)
    return 1 if facts.pulp and th < 1 and int(facts.target) >= 1 else th


def luck_options(facts: RollFacts, luck_available: Optional[int]) -> List[LuckOption]:
    """Every reachable upgrade (see ``upgrade_targets``) that the available Luck can pay for
    and the profile's per-roll Luck cap allows. ``luck_available=None``: Luck not limiting. Two levels bought with
    the same number (Pulp's 01) are one option, the higher."""
    out: List[LuckOption] = []
    for diff in upgrade_targets(facts):
        th = _luck_threshold(facts, diff)
        if th < 1:
            continue
        if out and out[-1].effective == th:
            out.pop()
        cost = facts.natural - th
        if cost <= 0 or (luck_available is not None and cost > luck_available) or _over_cap(facts, cost):
            continue
        out.append(LuckOption(diff, cost, th, luck_adjusted_level(th, facts.target, facts.rules, facts.difficulty)))
    return out


def luck_kind_reason(facts: RollFacts) -> Optional[str]:
    """Why a roll of this kind never takes Luck (an i18n code), or None: the one decision for the refusal and for the
    result footer's "Luck spending on"."""
    if facts.attempt != "original":
        return "luck_not_on_pushed"
    if facts.subject_kind == "numeric" or not facts.has_investigator or facts.luck_scope == "none":
        return "luck_needs_investigator"
    if facts.subject_kind == "characteristic" and facts.subject_key in _NO_LUCK_SUBJECTS:
        return _NO_LUCK_SUBJECTS[facts.subject_key]
    return None


def augmented_luck(facts: RollFacts, numbers: Tuple[int, int], *, current_luck: Optional[int],
                   spending_allowed_now: bool, is_latest: bool, age_seconds: float
                   ) -> Tuple[Optional[str], List[LuckOption]]:
    """Fix FX15C, C-5: luck_eligibility for a declared augmented use (cocbot.pulp.augment): the same refusals, but the
    options buy the roll down to the two numbers it is compared with, (a fifth of the skill, Cthulhu Mythos), each
    priced at the roll less that number; one number that meets both is the option for both (the bot's reading)."""
    from cocbot.pulp.augment import LUCK_BOTH, LUCK_FIFTH, LUCK_MYTHOS
    kind = luck_kind_reason(facts)
    if kind is not None:
        return kind, []
    if not (facts.rules_allow_luck and spending_allowed_now):
        return "luck_rule_off", []
    if facts.luck_spent:
        return "luck_already_spent", []
    if facts.natural_level == SuccessLevel.FUMBLE:
        return "luck_not_on_fumble", []
    fifth, mythos = (int(n) for n in numbers)
    found = {}
    for n in (fifth, mythos):
        if 1 <= n < facts.natural:
            both = n <= fifth and 1 <= mythos and n <= mythos
            found[n] = LUCK_BOTH if both else LUCK_FIFTH if n <= fifth else LUCK_MYTHOS
    if not found:
        return "fx15c_luck_aug_none", []
    if not is_latest:
        return "luck_not_latest", []
    if age_seconds > LUCK_WINDOW_SECONDS:
        return "luck_expired", []
    if current_luck is None:
        return "luck_unavailable", []
    every = [LuckOption(found[n], facts.natural - n, n, luck_adjusted_level(n, facts.target, facts.rules,
                                                                          facts.difficulty))
             for n in sorted(found, reverse=True)]
    capped = [o for o in every if not _over_cap(facts, o.cost)]
    if not capped:
        return "luck_over_cap", []
    options = [o for o in capped if o.cost <= current_luck]
    if not options:
        return "luck_not_enough", []
    return None, options


def luck_eligibility(facts: RollFacts, *, current_luck: Optional[int], spending_allowed_now: bool,
                     is_latest: bool, age_seconds: float, combined=None) -> Tuple[Optional[str], List[LuckOption]]:
    """``(None, options)`` when Luck can be spent, else ``(reason_code, [])``.

    Reason codes are i18n catalogue entries.
    """
    kind = luck_kind_reason(facts)
    if kind is not None:
        return kind, []
    if not (facts.rules_allow_luck and spending_allowed_now):
        return "luck_rule_off", []
    if facts.luck_spent:
        return "luck_already_spent", []
    if facts.natural_level == SuccessLevel.FUMBLE:
        return "luck_not_on_fumble", []
    targets = upgrade_targets(facts)
    if not targets:
        return "luck_no_upgrade", []       # already Extreme or Critical
    if not is_latest:
        return "luck_not_latest", []
    if age_seconds > LUCK_WINDOW_SECONDS:
        return "luck_expired", []
    if current_luck is None:
        return "luck_unavailable", []
    if combined is not None:
        from cocbot.rolls.combined import prices
        options = prices(combined, targets)
        if not options:
            return "luck_unreachable", []
        capped = [o for o in options if not _over_cap(facts, o.cost)]
        if not capped:
            return "luck_over_cap", []
        affordable = [o for o in capped if o.cost <= current_luck]
        return (None, affordable) if affordable else ("luck_not_enough", [])
    if all(_luck_threshold(facts, d) < 1 for d in targets):
        return "luck_unreachable", []
    if facts.luck_cap and not luck_options(facts, None):
        return "luck_over_cap", []
    options = luck_options(facts, current_luck)
    if not options:
        return "luck_not_enough", []
    return None, options
