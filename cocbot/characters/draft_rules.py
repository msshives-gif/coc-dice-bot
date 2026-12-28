"""These checks and limits govern investigator values, ruleset changes and readiness to finish."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from cocbot.characters.models import CHAR_COLUMNS, Investigator
from engine.errors import InvalidState, ValidationError
from engine.text.i18n import Msg
from cocbot.rulesets import normalize

NOTES_MAX = 1000

# Review notes about points left unspent: not kept with a finished hero (the finish confirmed them).
UNSPENT_NOTE_CODES = frozenset({"warn_occ_unspent", "warn_int_unspent", "warn_arch_unspent", "xp_warn_unspent"})
AGE_MIN, AGE_MAX = 1, 150
PULP_AGE_MIN, PULP_AGE_MAX = 15, 90   # docs/PULP.md 1.4 (book p. 23)
TALENTS_ALLOWED_RANGE = (0, 4)        # docs/PULP.md 1.20: 0, 1, 2 (default), 3 or 4 talents at creation
SKILL_MIN, SKILL_MAX = 0, 200  # sanity guard; 7e skills can exceed 99 via improvement

DEFAULT_CREATION_TALENTS = 2          # investigators.creation_talents default (docs/PULP.md 1.8)


@dataclass(frozen=True)
class RulesetSwitch:
    """Result of ``InvestigatorService.switch_ruleset``: the hero and what the switch cleared, as codes:
    characteristics, luck, current_values, archetype, low_pulp_hp, talents_allowed, talents,
    archetype_points, occupation, ruleset_skills (only those that held something)."""
    investigator: Investigator
    cleared: Tuple[str, ...]


@dataclass(frozen=True)
class _SwitchPlan:
    """A ruleset switch computed but not written (``InvestigatorService._switch_plan``)."""
    ruleset: str
    changes: Dict[str, object]
    cleared: Tuple[str, ...]
    drop_occupation: bool


# Skills of a ruleset other than the bound one (a parameter): rows on them go with a switch.
_OTHER_RULESET_SKILLS = "SELECT key FROM skill_defs WHERE ruleset IS NOT NULL AND ruleset <> ?"


def _check_pulp_age(age: Optional[object]) -> None:
    """docs/PULP.md 1.4 (book p. 23): a Pulp hero's age, when given, is 15 to 90."""
    if age is not None and not PULP_AGE_MIN <= int(age) <= PULP_AGE_MAX:  # type: ignore[arg-type]
        raise ValidationError(Msg("pulp_age_range", lo=PULP_AGE_MIN, hi=PULP_AGE_MAX, age=age))


def _clean_ruleset(value: object) -> str:
    try:
        return normalize(value)
    except ValueError:
        from engine.text.i18n import Msg
        raise ValidationError(Msg("ruleset_invalid", value=str(value))) from None


def _skill_value(value: Optional[object], skill: object, names) -> Optional[int]:
    """A skill's value from a command or form (blank: None), as ``parse_int``; its refusals name the skill in the
    viewer's language (``skill``: its key, or its names by language for a specialization; ``names`` as for Msg)."""
    if value is None:
        return None
    if isinstance(value, int):
        n = value
    else:
        s = str(value).strip()
        if s == "":
            return None
        try:
            n = int(s)
        except ValueError:
            raise ValidationError(Msg("skill_value_whole", names, skill=skill, text=s)) from None
    if not SKILL_MIN <= n <= SKILL_MAX:
        raise ValidationError(Msg("skill_value_range", names, skill=skill, lo=SKILL_MIN, hi=SKILL_MAX, n=n))
    return n


def _age_after_numbers(inv: Investigator, changes: Dict[str, object]) -> None:
    """Characteristics written again: the Age step's record goes stale when the write changes numbers it
    was done for (cocbot.characters.age.after_new_numbers), so the step asks to be done again."""
    from cocbot.characters import age as age_rules
    new = {k: changes[col] for k, col in CHAR_COLUMNS.items() if col in changes}     # type: ignore[misc]
    stale = age_rules.after_new_numbers(inv, new)
    if stale is not None:
        changes["age_band"] = stale


def _refuse_blank_undo(inv: Investigator, rec) -> None:
    """An undo never writes into a characteristic that is blank now: refused, saying what to enter."""
    from cocbot.characters import age as age_rules
    blank = age_rules.blank_for_undo(inv, rec)
    if blank:
        raise InvalidState(Msg("ag_err_undo_blank", stats=", ".join(blank), age=rec.get("age", "?")))


def zero_stops(inv: Investigator) -> list:
    """What stops Finish however the sheet was made: CON 0 (dead, Keeper Rulebook p. 37) or a starting
    Sanity of 0 (permanently insane, p. 156; Pulp Cthulhu p. 74). Passed only by changing the numbers (ours: a Keeper
    who wants such a hero sets Sanity after the join, which marks it Permanent)."""
    out = []
    if inv.characteristics.get("CON") is not None and int(inv.characteristics["CON"]) <= 0:
        out.append(Msg("sw_p_con_zero"))
    if inv.is_complete and inv.san is not None and int(inv.san) <= 0:
        out.append(Msg("sw_p_san_zero", san=int(inv.san)))
    elif inv.is_complete and starting_sanity(inv) is not None and int(starting_sanity(inv)) <= 0:
        out.append(Msg("sw_p_san_zero", san=int(starting_sanity(inv))))     # the starting Sanity Finish
    from cocbot.pulp.psychic_points import stops          # psychic points need the talent (P p. 20)
    return out + stops(inv)                                                   # stores, whatever Sanity was typed


def starting_sanity(inv: Investigator) -> Optional[int]:
    """The starting Sanity Finish keeps: POW less what the experience package's Mythos takes; None
    without POW."""
    pow_ = inv.characteristics.get("POW")
    return None if pow_ is None else max(0, int(pow_) - int(inv.experience_san or 0))
